# 호스트의 Kafka Connect FileConfigProvider가 systemd 자격 증명 파일을 읽게 한다.
with_entries(
  .value |= sub("^\\$\\{env:(?<property>TMI_CDC_[A-Z_]+)\\}$";
    "${\($provider):\($credential):\(.property)}")
)
