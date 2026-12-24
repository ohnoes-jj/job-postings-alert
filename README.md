# job-postings-alert

삼성전자(삼성커리어스)·SK하이닉스(SK채용) 채용공고를 매일 08:30 KST 에 확인하고,
결과를 A 웹훅 루틴 `sk-github-actions` 로 보냅니다. 새 공고가 없어도 매일 1회 전송합니다.

- `check_jobs.py`: 공고 수집, `seen.json` 과 비교, 웹훅 전송
- 삼성전자: `POST https://www.samsungcareers.com/hr/list.data` 전체 목록에서 회사명이
  삼성전자 / 삼성전자 DX부문 / 삼성전자 DS부문 인 공고만 사용 (삼성전자판매 등 제외)
- SK하이닉스: `POST https://www.skcareers.com/Recruit/GetRecruitList`, `corpCode=10004`
  (10018 은 SK주식회사(AX)). 한국어 응답을 위해 `_culture=ko-KR` 쿠키 사용
- 최초 실행: 현재 공고를 기준선으로 저장하고 payload 의 `current_postings` 로 전달, `first_run: true`
- payload: `checked_at`, `first_run`, `new_postings`, `new_count`, `active_count`, `current_postings`, `errors`
- 시크릿: `JOB_WEBHOOK_URL`, `JOB_WEBHOOK_SECRET` (Authorization: Bearer)
