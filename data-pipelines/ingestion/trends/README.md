# 검색 트렌드로 글감 찾기

SNS 글쓰기 화면에 표시되는 주제는 [내부 수요·공급 집계](../../transforms/keyword_gap_daily.py)와 [승인 조건](../../../docs/design/approved-writing-topics.md)을 따릅니다. 아래 도구는 가상 회원에게 줄 소재를 외부 자료에서 고릅니다.

네이버의 [검색어 트렌드 API](https://api.ncloud-docs.com/docs/naver-api-hub-search-trend)에서 **지난주보다 검색이 많이 오른 주제**를 고릅니다. 고른 주제는 가상 회원이 쓸 글감으로 씁니다. 서비스 DB에는 연결하지 않고, 글을 올리지도 않습니다.

## 실행

추가로 설치할 것은 없습니다. 키는 네이버 클라우드의 NAVER API HUB에서 받습니다.

```bash
export NAVER_API_KEY_ID=... NAVER_API_KEY=...
python data-pipelines/ingestion/trends/search_trend.py --out rising.json
```

```json
{
  "last_day": "2026-12-23",
  "picks": [
    { "interest": "운동", "topic": "러닝", "words": ["러닝", "달리기", "러닝화"], "growth": 1.62 }
  ]
}
```

## 주제 바꾸기

[keywords.json](keywords.json)을 고칩니다. 관심사 이름은 [페르소나](../../../simulation/personas/generate.py)의 관심사와 같게 둡니다. 그래야 그 관심사를 가진 회원에게 글감을 줄 수 있습니다. 주제 하나에 검색어를 20개까지 묶을 수 있습니다.

## 고르는 기준

| 기준 | 값 | 이유 |
| --- | --- | --- |
| 비교 | 최근 7일 ÷ 그 전 7일 | 요일이 같아 주말 영향이 없음 |
| 증가율 | 1.3배 이상 | 가정값. 결과를 보고 조정 |
| 값이 있는 날 | 14일 중 12일 이상 | 검색이 아주 적은 주제는 변화가 우연일 수 있음 |
| 결과 | 관심사마다 2개, 모두 10개까지 | 한 분야로 쏠리지 않게 함 |

API는 검색 횟수가 아니라 요청마다 가장 큰 값을 100으로 둔 비율을 줍니다. 그래서 주제마다 따로 묻고, **주제끼리 어느 쪽이 더 인기 있는지는 비교하지 않습니다.** 한 번 실행하면 주제 수만큼(지금 55번) 호출하며, 한도는 한 달 5만 번입니다.

## 지킬 것

- **받은 수치를 저장하지 않습니다.** [이용약관](https://guide.ncloud-docs.com/docs/apihub-overview)이 제공 목적에 맞지 않는 저장과 가공을 금지합니다. `external_trend_daily`에 넣는 것은 네이버에 확인한 뒤에 합니다.
- 키는 환경 변수로만 넣고 커밋하지 않습니다.
- 많이 오른 주제에 사건·사고가 섞일 수 있습니다. 글로 쓰기 전에 사람이 확인합니다.
