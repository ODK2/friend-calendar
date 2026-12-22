-- 🔥 집착 캘린더 (Obsessive Calendar) Supabase PostgreSQL Schema
-- Supabase SQL Editor에 그대로 복사하여 실행하세요.

CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- 1. 사용자 정보
CREATE TABLE IF NOT EXISTS users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    nickname VARCHAR(50) NOT NULL,
    birthday DATE,
    pin_hash VARCHAR(200), -- 재접속용 PIN 해시
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. 친구 모임방
CREATE TABLE IF NOT EXISTS rooms (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(100) NOT NULL,
    invite_code VARCHAR(12) NOT NULL UNIQUE,
    interrogate_weekday VARCHAR(5) NOT NULL DEFAULT '18:00',  -- 평일 방 전원 취조 시각
    interrogate_weekend VARCHAR(5) NOT NULL DEFAULT '12:00',  -- 주말 방 전원 취조 시각
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 3. 방 소속 멤버
CREATE TABLE IF NOT EXISTS room_members (
    room_id UUID NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    joined_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (room_id, user_id)
);

-- 4. 기본 근무 루틴
CREATE TABLE IF NOT EXISTS work_schedules (
    user_id UUID PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    schedule_type VARCHAR(20) NOT NULL DEFAULT 'fixed', -- 'fixed' | 'shift'
    work_days JSONB NOT NULL DEFAULT '[1, 2, 3, 4, 5]'::jsonb, -- ISO 요일 (1=월 ~ 7=일)
    start_time TIME NOT NULL DEFAULT '09:00:00',
    end_time TIME NOT NULL DEFAULT '18:00:00',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 5. 예외 일정 (연차/휴무: off, 야근/선약: busy, 교대근무 추가 출근: work)
CREATE TABLE IF NOT EXISTS schedule_exceptions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    target_date DATE NOT NULL,
    type VARCHAR(10) NOT NULL CHECK (type IN ('off', 'busy', 'work')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (user_id, target_date)
);

-- 6. 일일 취조 기록
CREATE TABLE IF NOT EXISTS daily_interrogations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    room_id UUID NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
    target_date DATE NOT NULL,
    has_plan BOOLEAN,
    detail_choice VARCHAR(50),
    status_text TEXT,
    retry_count INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_notified_at TIMESTAMPTZ,
    answered_at TIMESTAMPTZ,
    UNIQUE (user_id, room_id, target_date)
);

-- 7. 이벤트 (번개/식사, 여행, 생일 파티)
CREATE TABLE IF NOT EXISTS events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    room_id UUID NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
    creator_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    type VARCHAR(20) NOT NULL CHECK (type IN ('lightning', 'travel', 'birthday')),
    title VARCHAR(150) NOT NULL,
    candidate_slots JSONB NOT NULL DEFAULT '[]'::jsonb,
    extra_config JSONB NOT NULL DEFAULT '{}'::jsonb,
    deadline TIMESTAMPTZ NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'closed')),
    notified_3h BOOLEAN NOT NULL DEFAULT FALSE,
    notified_1h BOOLEAN NOT NULL DEFAULT FALSE,
    notified_10m BOOLEAN NOT NULL DEFAULT FALSE,
    notified_closed BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 8. 투표 기록
CREATE TABLE IF NOT EXISTS event_votes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    event_id UUID NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    selected_slots JSONB NOT NULL DEFAULT '[]'::jsonb,
    extra_options JSONB NOT NULL DEFAULT '{}'::jsonb,
    voted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (event_id, user_id)
);

-- 9. 푸시 알림 토큰
CREATE TABLE IF NOT EXISTS push_subscriptions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    endpoint TEXT NOT NULL UNIQUE,
    p256dh TEXT NOT NULL,
    auth TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 보조: 친구 찌르기 1시간 쿨타임 기록
CREATE TABLE IF NOT EXISTS nudge_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    event_id UUID NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    sender_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    target_user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    nudged_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 보조: 스케줄러 알림 중복 발송 방지 (여러 워커/재시작에도 1회만)
CREATE TABLE IF NOT EXISTS notification_logs (
    key VARCHAR(200) PRIMARY KEY,
    sent_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 기존 DB 업그레이드용 (이미 테이블이 있으면 실행)
ALTER TABLE users ADD COLUMN IF NOT EXISTS pin_hash VARCHAR(200);
ALTER TABLE events DROP COLUMN IF EXISTS excluded_user_id;
ALTER TABLE schedule_exceptions DROP CONSTRAINT IF EXISTS schedule_exceptions_type_check;
ALTER TABLE schedule_exceptions ADD CONSTRAINT schedule_exceptions_type_check CHECK (type IN ('off', 'busy', 'work'));
ALTER TABLE rooms ADD COLUMN IF NOT EXISTS interrogate_weekday VARCHAR(5) NOT NULL DEFAULT '18:00';
ALTER TABLE rooms ADD COLUMN IF NOT EXISTS interrogate_weekend VARCHAR(5) NOT NULL DEFAULT '12:00';

-- 인덱스
CREATE INDEX IF NOT EXISTS idx_room_members_user ON room_members(user_id);
CREATE INDEX IF NOT EXISTS idx_schedule_exceptions_user_date ON schedule_exceptions(user_id, target_date);
CREATE INDEX IF NOT EXISTS idx_daily_interrogations_room_date ON daily_interrogations(room_id, target_date);
CREATE INDEX IF NOT EXISTS idx_events_room_status ON events(room_id, status);
CREATE INDEX IF NOT EXISTS idx_event_votes_event ON event_votes(event_id);
CREATE INDEX IF NOT EXISTS idx_push_subscriptions_user ON push_subscriptions(user_id);
CREATE INDEX IF NOT EXISTS idx_nudge_logs_lookup ON nudge_logs(event_id, sender_id, target_user_id, nudged_at DESC);
