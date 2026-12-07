# 독서동호회 도서 구매 신청 서비스

## 프로젝트 개요
독서동호회 회원들이 Yes24 도서 링크로 구매 신청하고, 본인 부담금을 확인하며, 관리자가 일괄 구매를 진행하는 사내 웹 서비스.

## 기술 스택
- **Framework**: Python + Streamlit
- **Hosting**: fdfwtools 플랫폼의 docker compose 서비스 `bdbd` (`https://fdfwtools.vieworks.com/bdbd/`)
- **Database**: Google Sheets API (gspread, pandas)
- **Scraping**: requests + BeautifulSoup4
- **Export**: openpyxl (Excel)

## 개발 규칙
- 코드 포맷팅: ruff. Stop hook은 전역 `ruff`를 부르는데 개발 서버(`~/Club-Book-Order-Service`)에는
  없어서 실제로는 동작하지 않는다. `.venv/bin/ruff`로 직접 실행하되, 기존 코드와 줄바꿈 기준이 달라
  `ruff format`이 손대지 않은 줄까지 바꾸므로 변경한 부분만 반영할 것
- 테스트: pytest
- 언어: 코드(영문), UI/주석(한국어)
- secrets.toml은 절대 커밋하지 않을 것
- Plan 기반 작업 완료 시 `/update-docs`를 실행하여 문서 동기화 확인할 것 (단순 수정은 생략 가능)
- **시트 스키마 변경 시 반드시 `scripts/setup_sheets.py`도 함께 업데이트할 것**: 신규 시트 추가, 컬럼 추가/변경/삭제가 발생하면 해당 시트의 생성 로직과 기존 시트 마이그레이션 로직을 모두 반영해야 함

## 프로젝트 구조
```
├── app.py                  # Streamlit 메인 앱 (st.navigation 기반)
├── pages/
│   ├── home.py             # 홈 - 서비스 안내
│   ├── login.py            # 로그인 / 프로필 (PIN 변경)
│   ├── dashboard.py        # 도서 구매 신청 및 현황 조회
│   └── admin.py            # 관리자 (회원/주문/회비 관리, 대리 신청, Excel)
├── utils/
│   ├── __init__.py         # 데이터 모델
│   ├── sheets.py           # Google Sheets CRUD
│   ├── scraper.py          # Yes24 스크래핑
│   ├── settlement.py       # 정산 로직
│   ├── fee.py              # 회비 분기 계산 (순수 함수, "YYYY-Qn")
│   ├── bank_parser.py      # 하나은행 거래내역 엑셀 파싱 및 회원 매칭
│   ├── navigation.py       # 네비게이션 페이지 목록 생성
│   └── sidebar.py          # 사이드바 및 session_state 초기화
├── scripts/
│   ├── setup_sheets.py     # Google Sheets 초기 설정 및 마이그레이션 스크립트
│   ├── start_server.sh     # 개발 서버 기동 (nohup + 헬스체크). 운영 아님
│   └── stop_server.sh      # 개발 서버 중지
├── requirements.txt
├── .streamlit/
│   ├── config.toml         # baseUrlPath="bdbd", loopback 바인딩
│   ├── secrets.toml.example
│   └── secrets.toml        # (gitignore 대상)
└── tests/
```

## 호스팅 구조
- Yes24가 해외 IP·프록시를 차단하여 Streamlit Community Cloud에서 사내 호스팅으로 이전함
- **운영은 fdfwtools 플랫폼의 docker compose 서비스 `bdbd`(컨테이너 `fdfwtools-bdbd-1`)다.**
  플랫폼 저장소는 `code.vieworks.com/dynamic/fdfwtools-platform`, VM 체크아웃은 `/srv/fdfwtools/platform`이고
  `ops` 계정에서 조작한다. 배포·복구 명령의 정본은 플랫폼 `docs/RUNBOOK.md`
- **이 체크아웃(`~/Club-Book-Order-Service`)은 개발용이다.** `scripts/start_server.sh`로 띄우는
  `127.0.0.1:8501`은 운영 트래픽을 받지 않으며, 재기동해도 운영에 반영되지 않는다
- 요청 경로: nginx 컨테이너 → `bdbd:8501/bdbd/`. 라우팅과 SSO 면제는 플랫폼 `services.json`의 `bdbd`
  항목이 정한다(`auth: "skip"` — SSO 없이 앱 자체 이름+PIN 인증만 사용)
- **nginx는 경로 프리픽스를 벗기지 않는다** → `baseUrlPath = "bdbd"` 필수
- **배포**: 개발은 워크트리에서 하고 `main`에 머지 → origin(GitHub)에 푸시한 뒤, `ops` 계정에서
  `cd /srv/fdfwtools/platform && bin/deploy.sh bdbd <커밋>`. 플랫폼이 GitHub에서 그 커밋을 받아
  이미지를 빌드하고 bdbd만 교체한 뒤 healthy를 기다린다. 되돌리기는 `bin/deploy.sh rollback bdbd`.
  운영 중인 커밋은 `deploy/.env`의 `BDBD_TAG`(`<커밋 12자리>-<플랫폼 트리 해시>`)로 확인한다
- 이미지는 플랫폼의 `deploy/services/bdbd/Dockerfile`이 정의한다. 런타임은 **Python 3.14**다
  (저장소 `.python-version`의 3.12와 다름, 3.14라서 `pandas<3` 고정)
- **의존성 버전은 플랫폼 `deploy/services/bdbd/constraints.txt`가 고정한다.** `requirements.txt`는
  하한만 있으므로, 의존성을 추가하거나 버전을 올리면 플랫폼 constraints.txt도 함께 바꿔야 한다
- 운영 secrets는 플랫폼 `/srv/fdfwtools/secrets/bdbd-secrets.toml`이 컨테이너의
  `~/.streamlit/secrets.toml`로 붙는다. 자동 기동·재시작은 docker가 한다(`restart: unless-stopped`)
- `SCRAPER_API_KEY`(ScrapingBee)를 설정하지 않으면 `utils/scraper.py`가 자동으로 direct 모드로 동작함. 사내 호스팅에서는 설정하지 말 것
- 개발 서버의 의존성은 venv 사용 (시스템 Python은 PEP 668로 보호됨)
- **개발 서버의 secrets는 `~/.streamlit/secrets.toml`(전역)에 둔다.** 저장소 밖이라 브랜치 전환·워크트리
  생성에도 유지된다. Streamlit은 프로젝트 로컬을 먼저 보고 없으면 전역을 읽으므로,
  다른 자격증명으로 테스트할 때만 프로젝트에 `.streamlit/secrets.toml`을 둔다.
  `scripts/setup_sheets.py`도 같은 순서로 탐색한다
- 개발 서버와 운영은 **같은 Google Sheets**를 쓴다. 개발 서버에서 쓰기 동작을 시험하면 운영 데이터가 바뀐다

## 핵심 비즈니스 로직
- 정산: 동호회 지원금 = floor(min(월 총액 / 2, 30000)), 본인 부담 = 총액 - 지원금
- 인증: 이름 + PIN(4자리) 로그인 (Members 시트 검증), 관리자는 추가 비밀번호
- 마감: 접속 시 auto_close_datetime 체크 방식 (cron 미사용)
- 회비: 분기("YYYY-Qn") 단위로 MembershipFees 시트에 기록하며, **행의 존재 자체가 '납부'**를
  의미한다 (미납 = 행 없음, 납부 해제 = 행 삭제). 유효 분기는 접수월(`current_order_month`)에서
  파생하므로 접수월이 다음 분기로 넘어가면 초기화 작업 없이 전원이 미납이 된다.
  `MemberRecord.fee_paid`는 MembershipFees에서 파생하고, `Members.Fee_Paid` 컬럼은
  스프레드시트를 직접 열어보는 관리자를 위한 표시용 미러일 뿐이라 읽기에는 쓰지 않는다
