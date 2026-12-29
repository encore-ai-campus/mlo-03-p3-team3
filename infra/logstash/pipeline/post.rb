# frozen_string_literal: true

require "json"
require "time"

def register(_params)
  @states = {
    "post.created" => %w[active], "post.updated" => %w[active],
    "post.hidden" => %w[hidden], "post.restored" => %w[active],
    "post.deleted" => %w[deleted], "post.captured" => %w[active hidden deleted]
  }.freeze
  @envelope = %w[event_id event_seq event_type schema_version occurred_at aggregate_type aggregate_id payload].sort.freeze
  @fields = %w[post_id author_id status version title content tags created_at updated_at].sort.freeze
end

def positive_id?(value)
  value.is_a?(Integer) && value.between?(1, (1 << 64) - 1)
end

def utc_millis?(value)
  return false unless value.is_a?(String) && /\A[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z\z/.match?(value)

  Time.iso8601(value).utc.iso8601(3) == value
rescue ArgumentError
  false
end

def validate(data, key)
  return "object" unless data.is_a?(Hash)
  return "schema_version" unless data["schema_version"].eql?(2)
  return "aggregate_type" unless data["aggregate_type"] == "post"
  states = @states[data["event_type"]]
  return "event_type" unless states
  uuid = data["event_id"]
  return "event_id" unless uuid.is_a?(String) && /\A[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\z/i.match?(uuid)
  seq = data["event_seq"]
  return "event_seq" unless seq.is_a?(Integer) && seq.between?(1, (1 << 63) - 1)
  return "envelope" unless data.keys.sort == @envelope && utc_millis?(data["occurred_at"])

  post = data["payload"]
  return "payload" unless post.is_a?(Hash)
  id = post["post_id"]
  return "post_id" unless positive_id?(id)
  return "author_id" unless positive_id?(post["author_id"])
  return "aggregate_id" unless id.eql?(data["aggregate_id"])
  return "message_key" unless id.to_s == key
  return "created_at" unless utc_millis?(post["created_at"])
  return "status" unless states.include?(post["status"])
  return "fields" unless post.keys.sort == @fields
  return "version" unless post["version"].is_a?(Integer)
  return "updated_at" unless utc_millis?(post["updated_at"])
  if post["status"] == "active"
    return "text" unless post["title"].is_a?(String) && post["content"].is_a?(String)
    return "tags" unless post["tags"].is_a?(Array) && post["tags"].all? { |tag| tag.is_a?(String) }
  elsif !post["title"].nil? || !post["content"].nil? || post["tags"] != []
    return "private_text"
  end
  nil
end

def rejection(event, code, kind = "contract")
  # 예외 메시지나 원본 이벤트에서 임의 문자열을 가져오지 않는다.
  record = { "failed_at" => Time.now.utc.iso8601(3), "topic" => "tmi.posts.changed.v1",
             "failure_type" => kind, "code" => code }
  %w[partition offset].each do |field|
    value = event.get("[@metadata][kafka][#{field}]")
    record[field] = value if value.is_a?(Integer) && value >= 0
  end
  [routed_event(record, "reject")]
end

def routed_event(fields, route)
  result = LogStash::Event.new(fields)
  result.remove("@timestamp")
  result.remove("@version")
  result.set("[@metadata][route]", route)
  result
end

def filter(event)
  data = JSON.parse(event.get("message"), max_nesting: 24, allow_nan: false)
  code = validate(data, event.get("[@metadata][kafka][key]"))
  return rejection(event, code) if code

  post = data.fetch("payload")
  fields = post.slice("post_id", "author_id", "status", "created_at")
  fields.merge!(post.slice("title", "content")) if post["status"] == "active"
  result = routed_event(fields, "index")
  result.set("[@metadata][id]", data["aggregate_id"].to_s)
  result.set("[@metadata][seq]", data["event_seq"])
  result.set("[@metadata][event_id]", data["event_id"])
  [result]
rescue JSON::ParserError
  rejection(event, "invalid_json", "parse")
rescue StandardError
  rejection(event, "filter_error", "internal")
end
