# 🔥 집착 캘린더 (Obsessive Calendar)

찐친 모임에서 약속 잡기 귀찮음과 잠수를 해결하기 위해 **퇴근 3분 전 자동 취조**와 **핵불닭맛 투표 집착 알림**을 보내는 0원 배포 모바일 웹 앱(PWA)입니다.

---

## 주요 기능

1. **기본 근무일 & 예외 일정 원터치 관리**
   - 직장인 고정형 / 교대·자유형 스위치, 근무 요일 & 출퇴근 시간 설정
   - 퇴근 3분 전 취조 시각 실시간 계산 안내 (밤 23:00 ~ 아침 08:00 매너 타임 자동 보류)
   - 미니 달력에서 연차/휴무(`off`: 취조 면제) 및 야근/선약(`busy`: 빈 시간 매칭 제외) 원터치 등록
2. **퇴근 3분 전 '취조 모드' & 오늘의 박제판**
   - 1단계(약속 유무) → 2단계(시간 / 성별) → 3단계(여자 포함 여부) 3초 바텀 시트 취조
   - 완료 시 핵불닭맛 박제 문구 자동 생성 및 모임방 상단 가로 스크롤 박제판 공유
   - 미응답 시 +10분 / +30분 / +60분 추격 푸시 후 **연락 두절(배신 유력)** 자동 박제
3. **이벤트 생성 & 집착 투표**
   - 유형별 맞춤 투표: `번개/식사`, `여행(1박+)`, `생일 파티(D-14 알림)`
   - 모임원 근무/예외 일정을 계산해 빈 시간대 Top 3~5 자동 추천 (`matcher.py`)
   - 마감 3시간 전 / 1시간 전 / 10분 전 미투표자 집착 알림 + 마감 초과 시 **잠수왕** 박제
   - 이미 투표한 친구의 미투표자 `[💢 찌르기]` (1시간 쿨타임 적용)

---

## 로컬 실행 방법

### 1. 백엔드 (FastAPI)

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# (선택) Web Push VAPID 키 발급 후 .env에 저장
cp .env.example .env
python scripts/generate_vapid.py

# 서버 실행 (기본적으로 로컬 SQLite DB 자동 생성, Supabase URL 입력 시 PostgreSQL 연동)
uvicorn app.main:app --reload --port 8000
```

- API 문서(Swagger UI): `http://localhost:8000/docs`
- 헬스체크: `http://localhost:8000/health`

### 2. 프론트엔드 (React + Vite + Tailwind PWA)

```bash
cd frontend
npm install
npm run dev
```

- 브라우저 접속: `http://localhost:5173`
- 온보딩 화면에서 **「가상 친구 3명이 있는 데모방 바로 체험하기」**를 누르면 즉시 박제판, 공유 캘린더, 투표, 찌르기를 모두 체험할 수 있습니다.

---

## 0원 무료 배포 가이드

서버 하나(Render)가 화면과 API를 같이 서빙하고, DB만 Supabase를 씁니다. Vercel은 필요 없습니다.

1. **Supabase (PostgreSQL):** 새 프로젝트 생성 (리전: Seoul) → 상단 **Connect** → **Session pooler** URI 복사 후 `[YOUR-PASSWORD]`를 DB 비밀번호로 교체
   - 테이블은 서버가 처음 뜰 때 자동 생성(+RLS 활성화)됩니다. 미리 만들고 싶으면 SQL Editor에서 [`supabase_schema.sql`](./supabase_schema.sql) 실행 (모델에서 자동 생성: `backend/scripts/gen_supabase_schema.py`)
   - Direct connection은 IPv6 전용이라 Render에서 접속이 안 됩니다. 반드시 Session pooler 주소를 쓰세요.
2. **Render:** GitHub 연결 → **New > Blueprint** → 이 저장소 선택 ([`render.yaml`](./render.yaml), Docker) → `DATABASE_URL`, `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY` 입력 (VAPID는 `backend/.env`와 같은 값)
3. **cron-job.org (무료):** 10분마다 `GET https://<render-url>/health` 등록. 무료 서버는 15분간 요청이 없으면 잠들어서 18:00 취조가 안 울립니다.
4. **친구들 설치:** Render 주소를 단톡방에 공유 → iOS Safari / Android Chrome에서 **[홈 화면에 추가]** 후 알림 켜기
