# 독서동호회 도서 구매 신청 서비스

독서동호회 회원들이 Yes24 도서 링크로 구매 신청하고, 동호회 지원금 기반 본인 부담금을 자동 정산받으며, 관리자가 일괄 구매를 진행할 수 있는 사내 웹 서비스입니다.

## 주요 기능

- **도서 신청**: Yes24 URL 입력만으로 도서 정보 자동 조회 및 신청
- **자동 정산**: 동호회 지원금(최대 30,000원) 자동 계산, 본인 부담금 확인 및 입금 완료 처리
- **관리자 기능**: 회원 관리, 회비 관리(분기별 납부 기록), 신청 현황 조회, 대리 신청, Excel 내보내기
- **자동 마감**: 지정 일시에 자동으로 신청 마감

## 기술 스택

| 구분 | 기술 |
|------|------|
| Framework | Python + Streamlit |
| Database | Google Sheets (gspread) |
| Hosting | 사내 fdfwtools 플랫폼 (docker compose, nginx 경유) |
| Scraping | requests + BeautifulSoup4 |
| Export | openpyxl (Excel) |
| Test | pytest |
| Formatting | ruff |

## 시작하기

### 1. 사전 준비

#### Google Cloud 설정

1. [Google Cloud Console](https://console.cloud.google.com/)에서 프로젝트 생성
2. 아래 두 API를 활성화:
   - **Google Sheets API**
   - **Google Drive API**
3. **서비스 계정** 생성 후 JSON 키 다운로드:
   - API 및 서비스 > 사용자 인증 정보 > 서비스 계정 생성
   - 키 탭 > 키 추가 > JSON

#### Google Sheets 준비

1. Google Sheets에서 스프레드시트 1개 생성
2. 서비스 계정 이메일(`client_email`)을 **편집자** 권한으로 공유

### 2. 의존성 설치

시스템 Python이 PEP 668(`externally-managed-environment`)로 보호되는 환경에서는 가상환경을 사용합니다.

```bash
python3 -m venv .venv && .venv/bin/python -m pip install -r requirements.txt
```

### 3. secrets.toml 설정

Streamlit은 **프로젝트 로컬 → 사용자 전역** 순으로 secrets를 찾습니다.

| 위치 | 용도 |
|------|------|
| `~/.streamlit/secrets.toml` | **권장.** 저장소 밖에 있어 브랜치 전환·워크트리 생성에도 자격증명이 유지됩니다. |
| `<프로젝트>/.streamlit/secrets.toml` | 다른 자격증명으로 테스트할 때. 존재하면 전역보다 우선합니다. |

운영 secrets는 이 위치가 아니라 플랫폼이 관리합니다(아래 "배포").

```bash
mkdir -p ~/.streamlit
cp .streamlit/secrets.toml.example ~/.streamlit/secrets.toml
chmod 600 ~/.streamlit/secrets.toml
```

```toml
[gcp_service_account]
type = "service_account"
project_id = ""
private_key_id = ""
private_key = ""
client_email = ""
client_id = ""
auth_uri = "https://accounts.google.com/o/oauth2/auth"
token_uri = "https://oauth2.googleapis.com/token"
auth_provider_x509_cert_url = "https://www.googleapis.com/oauth2/v1/certs"
client_x509_cert_url = ""

[spreadsheet]
name = "스프레드시트 이름"

[admin]
name = "관리자 이름"
password = "관리자 비밀번호"
```

- `[gcp_service_account]`: 다운로드한 JSON 키의 각 필드를 그대로 복사
- `[spreadsheet].name`: 생성한 Google Sheets 스프레드시트 이름과 동일하게 입력
- `[admin].name`: Members 시트에 등록된 관리자 이름과 동일하게 입력
- `[admin].password`: 관리자 로그인 시 사용할 비밀번호
- `SCRAPER_API_KEY`(선택): ScrapingBee 우회 키. **사내 호스팅에서는 설정하지 않습니다.**
  키가 없으면 `utils/scraper.py`가 자동으로 Yes24 직접 요청(direct 모드)으로 동작합니다.
  Yes24가 해외 IP를 차단하므로 해외 호스팅에서만 필요했던 값입니다.

### 4. Google Sheets 초기 설정

스프레드시트 내 워크시트(탭)와 헤더를 자동으로 생성하는 스크립트를 실행합니다.

```bash
python scripts/setup_sheets.py
```

이 스크립트는 다음 6개 워크시트를 생성합니다:

| 워크시트 | 헤더 | 설명 |
|----------|------|------|
| Members | `Name`, `PIN`, `Fee_Paid` | 회원 명부 (PIN: 4자리, Fee_Paid: 회비 납부 표시용 미러) |
| Orders | `Order_ID`, `Order_Month`, `Name`, `Book_URL`, `Title`, `Author`, `Price`, `Created_At`, `Publisher`, `ISBN` | 주문 내역 |
| Config | `Key`, `Value` | 서비스 설정 (접수월, 마감 여부, 자동마감 일시) |
| MembershipFees | `Name`, `Quarter`, `Paid_At` | 분기별 회비 납부 기록 (행 존재 = 납부) |
| Payments | `Name`, `Order_Month`, `Is_Paid`, `Paid_At` | 본인 부담금 입금 상태 (회비와 무관) |
| Logs | `Timestamp`, `Event_Type`, `Message` | 이벤트 로그 |

기존 스프레드시트에 대해서는 `Members.Fee_Paid`가 `true`인 회원을 현재 유효 분기의
`MembershipFees` 기록으로 백필합니다(멱등). `Fee_Paid` 컬럼은 제거하지 않고 표시용
미러로 남습니다.

### 5. 앱 실행 (개발용)

```bash
scripts/start_server.sh
```

중지는 `scripts/stop_server.sh`, 로그는 `logs/app.log`에서 확인합니다.

> ⚠️ 이 스크립트로 띄우는 서버는 **개발용**이며 운영 트래픽을 받지 않습니다. 재기동해도
> `https://fdfwtools.vieworks.com/bdbd/`에는 반영되지 않습니다. 운영 반영은 아래 "배포"를 따릅니다.
> 개발 서버도 운영과 같은 Google Sheets를 쓰므로, 쓰기 동작을 시험하면 운영 데이터가 바뀝니다.

로컬에서 프록시 없이 띄워볼 때는 `.streamlit/config.toml`의 `baseUrlPath` 때문에
`http://localhost:8501/bdbd/`로 접속해야 합니다.

## 프로젝트 구조

```
├── app.py                      # Streamlit 메인 앱 (st.navigation 기반, 자동마감 체크)
├── pages/
│   ├── home.py                 # 홈 - 서비스 안내
│   ├── login.py                # 로그인 / 프로필 (PIN 변경)
│   ├── dashboard.py            # 도서 구매 신청 및 정산 조회
│   └── admin.py                # 관리자 (회원/주문/회비 관리, 대리 신청, Excel 내보내기)
├── utils/
│   ├── __init__.py             # 데이터 모델 (BookInfo, Settlement, OrderRecord, MemberRecord, PaymentRecord, FeeRecord, ConfigRecord)
│   ├── sheets.py               # Google Sheets CRUD (캐싱, 재시도 포함)
│   ├── scraper.py              # Yes24 도서 정보 스크래핑
│   ├── settlement.py           # 정산 로직 (지원금 계산, 주문별 배분)
│   ├── fee.py                  # 회비 분기 계산 ("YYYY-Qn" 파싱/포맷, 순수 함수)
│   ├── bank_parser.py          # 하나은행 거래내역 엑셀 파싱 및 회원 매칭
│   ├── navigation.py           # 네비게이션 페이지 목록 생성
│   └── sidebar.py              # 사이드바 렌더링 및 session_state 초기화
├── scripts/
│   ├── setup_sheets.py         # Google Sheets 초기 설정 및 마이그레이션 스크립트
│   ├── start_server.sh         # 개발 서버 기동 (nohup + 헬스체크). 운영 아님
│   └── stop_server.sh          # 개발 서버 중지
├── tests/
│   ├── conftest.py             # 테스트 공통 픽스처
│   ├── test_scraper.py         # 스크래퍼 테스트
│   ├── test_settlement.py      # 정산 로직 테스트
│   ├── test_sheets.py          # Sheets CRUD 테스트
│   ├── test_members.py         # 회원 관리(PIN, 회비) 테스트
│   ├── test_fee.py             # 회비 분기 계산 테스트
│   ├── test_fee_records.py     # MembershipFees CRUD 테스트
│   ├── test_bank_parser.py     # 거래내역 파싱/매칭 테스트
│   ├── test_navigation.py      # 네비게이션 로직 테스트
│   └── test_integration.py     # 통합 테스트
├── docs/
│   ├── PRD.md                  # 제품 요구사항 정의서
│   └── TRD.md                  # 기술 요구사항 정의서
├── .streamlit/
│   ├── config.toml             # Streamlit 테마/서버 설정 (baseUrlPath, loopback 바인딩)
│   ├── secrets.toml.example    # secrets 템플릿
│   └── secrets.toml            # 인증 정보 (gitignore 대상)
└── requirements.txt
```

## 정산 로직

```
동호회 지원금 = floor(min(월 총액 / 2, 30000))
본인 부담금 = 월 총액 - 지원금
```

- 동호회가 총액의 50%를 지원하되, 월 최대 30,000원까지 지원
- 여러 건 신청 시 지원금은 각 주문의 가격 비율에 따라 배분

## 회비 관리

- 회비는 **분기(`YYYY-Qn`) 단위**로 `MembershipFees` 시트에 기록하며, **행의 존재 자체가
  '납부'**를 의미합니다. 미납은 행이 없는 상태이고, 납부 해제는 해당 행을 삭제하는 것입니다.
- 현재 유효 분기는 접수월(`Config.current_order_month`)에서 파생합니다. 접수월이 다음
  분기로 넘어가면 **별도 초기화 작업 없이 전 회원이 자동으로 미납**이 되고, 이전 분기
  기록은 연간 납부 현황에 그대로 남습니다.
- 신규 회원은 가입한 달이 포함된 분기의 회비를 납부한 것으로 간주하여 기록이 함께 생성됩니다.
- 관리자 페이지에서 분기별 납부 등록/해제, 연간 납부 현황 조회, 분기별 기록 일괄 삭제가 가능합니다.
  연간 납부 현황은 연도를 골라 전 회원의 1~4분기 납부 여부와 납부 횟수를 한 표로 보여 줍니다.
- `Payments` 시트는 도서 본인 부담금 입금용이며 회비와 무관합니다.

## 배포 (사내 fdfwtools 플랫폼)

Yes24가 해외 서버 IP와 프록시 경유 접근을 모두 차단하여, Streamlit Community Cloud에서는
도서 정보 조회가 동작하지 않습니다. 그래서 국내 IP를 쓰는 사내 fdfwtools 플랫폼에서 호스팅합니다.

### 구성

```
사용자 → https://fdfwtools.vieworks.com/bdbd/
       → nginx 컨테이너 (TLS 종료, 라우팅)
       → bdbd 컨테이너 bdbd:8501/bdbd/   (fdfwtools-bdbd-1)
       → Yes24 직접 요청 (국내 IP)
```

- 플랫폼은 VM의 docker compose 프로젝트 `fdfwtools`이며 `ops` 계정에서 조작합니다.
  플랫폼 저장소는 `code.vieworks.com/dynamic/fdfwtools-platform`, VM 체크아웃은 `/srv/fdfwtools/platform`입니다.
  명령의 정본은 플랫폼 [`docs/RUNBOOK.md`](http://code.vieworks.com/dynamic/fdfwtools-platform/-/blob/main/docs/RUNBOOK.md)입니다.
- 라우팅과 SSO 면제는 플랫폼 `services.json`의 `bdbd` 항목이 정합니다. 이 서비스는 SSO를
  적용하지 않고 앱 자체의 이름+PIN 인증만 사용합니다.
- nginx는 경로 프리픽스를 **벗기지 않고 그대로 전달**하므로, 이 앱이 직접 `/bdbd/` 아래에서
  서비스합니다. 관련 설정은 `.streamlit/config.toml`의 `baseUrlPath`입니다.
- 이미지는 플랫폼의 `deploy/services/bdbd/Dockerfile`이 정의합니다. 런타임은 **Python 3.14**이고,
  의존성 버전은 플랫폼의 `deploy/services/bdbd/constraints.txt`가 고정합니다.
- 운영 secrets는 플랫폼의 `/srv/fdfwtools/secrets/bdbd-secrets.toml`이 컨테이너의
  `~/.streamlit/secrets.toml`로 붙습니다.
- 컨테이너 자동 기동·재시작은 docker가 합니다(`restart: unless-stopped`).

### 배포 절차

1. 변경을 `main`에 머지하고 origin(GitHub)에 푸시합니다. 플랫폼은 GitHub에서 커밋을 받아 빌드합니다.
2. `ops` 계정에서 배포할 커밋을 지정해 실행합니다.

   ```bash
   cd /srv/fdfwtools/platform
   bin/deploy.sh bdbd <커밋>          # 빌드 → 태그 기록 → bdbd만 교체 → healthy 대기
   ```

3. 확인합니다. 운영 중인 커밋은 `deploy/.env`의 `BDBD_TAG`(`<커밋 12자리>-<플랫폼 트리 해시>`)입니다.

   ```bash
   (cd /srv/fdfwtools/platform/deploy && docker compose ps bdbd)   # healthy
   grep BDBD_TAG /srv/fdfwtools/platform/deploy/.env
   ```

되돌리기는 `bin/deploy.sh rollback bdbd`로 직전 태그로 돌아갑니다.

- 컨테이너를 교체하면 접속 중인 사용자의 연결이 잠깐 끊깁니다.
- 의존성을 추가하거나 버전을 올리면 `requirements.txt`와 함께 플랫폼의 `constraints.txt`도
  바꿔야 운영에 같은 버전이 들어갑니다. `requirements.txt`는 하한만 있습니다.

## 테스트

```bash
pytest
```
