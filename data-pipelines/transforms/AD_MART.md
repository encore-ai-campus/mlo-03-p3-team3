# 광고 노출 표와 학습 자료 (Spark)

[요청서 4](../../docs/planning/data-requests/04-ad-performance.md)의 데이터를 만듭니다. 무엇을 왜 세는지는 요청서에, 열의 뜻은 [데이터 사전](../../docs/data/gold-dictionary.md#martfact_ad_impression)에 있습니다.

| 작업 | 만드는 것 | 실행 |
| --- | --- | --- |
| [ad_mart.py](ad_mart.py) | 광고 DB 사본, `ad_ledger`, `ad_catalog`, `fact_ad_impression`, `ad_daily`, `ad_fatigue_daily` | 매일 06:00 |
| [ad_training.py](ad_training.py) | `/ai/ad_click_training/v=<만든 날짜>`와 설명 파일 `_card.json` | 필요할 때 사람이 |

## 매일 하는 일

1. [lake_daily](LAKE_DAILY.md)가 어제를 정리했는지 봅니다. 아니면 실패로 끝내고 10분 뒤 다시 합니다.
2. 거래 합계와 잔액을 견줍니다(DQ-S05). 다르면 멈춥니다.
3. 어제의 거래와 지금의 소재 정보를 복사합니다. 사진 위치는 [db_daily](db_daily.py)가 05:50에 뜬 `raw.db_media_assets`에서 읽습니다. 어제 사본이 없으면 아무것도 쓰지 않고 실패로 끝내고 10분 뒤 다시 합니다. **소재 정보는 이미 있으면 바꾸지 않습니다.** 지난날의 값을 되살릴 수 없기 때문입니다.
4. 최근 9일을 다시 만들고 날마다 검사합니다. 실패한 날은 이전 표를 그대로 둡니다. 어제 취소한 과금이 있으면 그 클릭의 8일 전부터 다시 만듭니다.

유효 노출과 무효 클릭의 기준값은 [ad_performance.py](ad_performance.py)의 것을 불러 씁니다. 관리자 리포트는 지금도 그 작업의 결과를 씁니다.

## 학습 자료 만들기

`gateway`에서 [again](../workflows/README.md#다시-계산하기)으로 실행합니다. 날짜는 마지막 날이고, 다음 날의 정리까지 끝나 있어야 합니다.

```bash
again ad_training --date 2027-01-20 --days 28
```

`_card.json`에서 행 수, 정답마다의 수와 비율, 뺀 이유, 빠진 날을 확인하고 씁니다. `_card.json`이 없는 폴더는 만들다 만 것입니다.

- `place_and_time_only`가 크면 회원과 소재의 특징이 비어 있는 행이 많다는 뜻입니다. 맞춤형 광고를 켰는지 기록하기 전의 노출이 모두 여기에 듭니다.
- `label_engaged`의 행이 `label`보다 적으면 반응을 붙이기 전에 만든 날이 섞인 것입니다. `ad_mart`를 그 날짜로 다시 실행하면 채워집니다.
- `catalog_saved_later`는 내보낸 뒤에 저장한 소재 정보를 쓴 행입니다. 새 소재의 첫날과 이 작업을 켜기 전의 날이 듭니다.

## 켜기

1. `gateway`에서 `prepare_vm.sh gateway`를 다시 실행합니다. HDFS에 `/ai` 폴더를 만듭니다.
2. Spark 작업의 DB 계정에 읽기 권한을 더합니다. 담당자 연락처와 거래 메모는 열 단위로 막습니다.

   ```sql
   GRANT SELECT (id, advertiser_id, type, amount, balance_after, campaign_id, creative_id, impression_id, reverses_id, created_at) ON tmi_ads.ad_transactions TO 'tmi_spark'@'<VM IP>';
   GRANT SELECT (impression_id, charged, clicked_at) ON tmi_ads.ad_clicks TO 'tmi_spark'@'<VM IP>';
   GRANT SELECT (id, ad_group_id, headline, body, media_id, landing_type, landing_post_id, link_type, enabled, review_status, version) ON tmi_ads.ad_creatives TO 'tmi_spark'@'<VM IP>';
   GRANT SELECT (id, campaign_id, placement, frequency_cap_daily, use_interest, status) ON tmi_ads.ad_groups TO 'tmi_spark'@'<VM IP>';
   GRANT SELECT (id, advertiser_id, objective, bid_type, bid_amount, daily_budget, total_budget, status, review_status) ON tmi_ads.ad_campaigns TO 'tmi_spark'@'<VM IP>';
   GRANT SELECT (id, profile_user_id, status) ON tmi_ads.advertisers TO 'tmi_spark'@'<VM IP>';
   ```

3. `ad.served`의 새 필드는 **MongoDB 컨슈머를 먼저, SNS 백엔드를 나중에** 배포합니다. 순서가 바뀌면 옛 컨슈머가 새 이벤트를 형식 오류로 격리합니다.
4. [배포](../../infra/spark/README.md#배포)하면 06:00에 예약됩니다. 권한이 없으면 이 작업만 실패하고 다른 작업에는 영향이 없습니다.

## 시험

```bash
cd tests/backend && python -m pytest tests/ads/test_ad_mart.py
```

표를 실제로 만드는 시험은 `pyspark==3.5.8`과 Java 17이 있을 때만 돕니다. **CI에는 없어 건너뜁니다.** 이 코드를 고치면 Spark가 있는 곳에서 돌려 봅니다.
