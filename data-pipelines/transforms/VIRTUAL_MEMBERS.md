# 가상 회원 명단

가입해서 쓰는 가상 회원의 번호를 `clean.virtual_members`에 하루 한 번 저장합니다. 실제 회원과 나눌 때 이 표 하나를 씁니다. **운영에는 아직 켜지 않았습니다.**

| 항목 | 내용 |
| --- | --- |
| 찾는 방법 | `tmi.users`에서 이메일이 `@sim.tmi.invalid`로 끝나는 회원. 가상 회사 계정도 들어감 |
| 저장하는 것 | `user_id` BIGINT 하나. **이메일은 가져오지 않음** |
| 빠지지 않는 것 | 탈퇴했거나 더 움직이지 않는 회원. 앞선 명단에 계속 더함 |
| 들어 있지 않은 것 | DB에 없는 90억번대 시험 번호. 이것은 `is_simulated`로 이미 뺌 |
| 순서 | [회원 일별 배치](MEMBER_RETENTION.md)보다 먼저 |

회원 일별 배치(06:10)는 같은 날짜의 완료된 명단을 읽고 겹친 번호는 한 번만 셉니다. 06:00 전까지 `dt=일자/_SUCCESS`를 두어야 하고, 없으면 그날 `clean.users.is_virtual`은 NULL입니다. 외부에서 관리하는 기존 Parquet 명단을 쓸 때는 `VIRTUAL_MEMBERS_PATH`로 지정합니다.

## 켜기 전에

이메일은 다른 Spark 작업이 읽지 못해야 하므로 **전용 계정**을 씁니다. 실행에는 DB 변경 승인이 필요합니다.

```sql
CREATE USER 'tmi_virtual'@'<VM IP>' IDENTIFIED BY '<비밀번호>';
GRANT SELECT (id, email) ON tmi.users TO 'tmi_virtual'@'<VM IP>';
```

`/etc/tmi-spark/spark.env`에 접속 정보를 더하고, 저장하지 않는 확인부터 합니다.

```ini
VIRTUAL_MEMBERS_DATABASE_URL=mysql+pymysql://tmi_virtual:<비밀번호>@<MariaDB 주소>:3306/tmi?charset=utf8mb4
```

```bash
run_batch.sh virtual_members --check   # 몇 명인지만 본다
run_batch.sh virtual_members           # 어제 날짜로 저장
```

나온 수를 실행기 PC의 가입 명단 줄 수와 대조합니다. 명단은 실행 폴더마다 따로 있고 가상 회사와 시험 회원도 있어, DB의 수가 더 많을 수 있습니다.
