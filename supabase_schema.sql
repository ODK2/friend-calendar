-- 🔥 집착 캘린더 Supabase(PostgreSQL) 스키마
-- 자동 생성 파일: backend/scripts/gen_supabase_schema.py (app/models.py 기준). 여러 번 실행해도 안전.
-- 참고: 서버가 처음 뜰 때도 같은 테이블을 자동으로 만든다.

CREATE TABLE IF NOT EXISTS notification_logs (
	key VARCHAR(200) NOT NULL, 
	sent_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (key)
);

CREATE TABLE IF NOT EXISTS rooms (
	id VARCHAR(36) NOT NULL, 
	name VARCHAR(100) NOT NULL, 
	invite_code VARCHAR(12) NOT NULL, 
	interrogate_weekday VARCHAR(5) DEFAULT '18:00' NOT NULL, 
	interrogate_weekend VARCHAR(5) DEFAULT '12:00' NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id)
);
CREATE UNIQUE INDEX IF NOT EXISTS ix_rooms_invite_code ON rooms (invite_code);

CREATE TABLE IF NOT EXISTS users (
	id VARCHAR(36) NOT NULL, 
	nickname VARCHAR(50) NOT NULL, 
	birthday DATE, 
	pin_hash VARCHAR(200), 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id)
);

CREATE TABLE IF NOT EXISTS daily_interrogations (
	id VARCHAR(36) NOT NULL, 
	user_id VARCHAR(36) NOT NULL, 
	room_id VARCHAR(36) NOT NULL, 
	target_date DATE NOT NULL, 
	has_plan BOOLEAN, 
	detail_choice VARCHAR(50), 
	status_text TEXT, 
	retry_count INTEGER NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	last_notified_at TIMESTAMP WITH TIME ZONE, 
	answered_at TIMESTAMP WITH TIME ZONE, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_interrogation_user_room_date UNIQUE (user_id, room_id, target_date), 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE, 
	FOREIGN KEY(room_id) REFERENCES rooms (id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS ix_daily_interrogations_room_id ON daily_interrogations (room_id);
CREATE INDEX IF NOT EXISTS ix_daily_interrogations_target_date ON daily_interrogations (target_date);
CREATE INDEX IF NOT EXISTS ix_daily_interrogations_user_id ON daily_interrogations (user_id);

CREATE TABLE IF NOT EXISTS events (
	id VARCHAR(36) NOT NULL, 
	room_id VARCHAR(36) NOT NULL, 
	creator_id VARCHAR(36) NOT NULL, 
	type VARCHAR(20) NOT NULL, 
	title VARCHAR(150) NOT NULL, 
	candidate_slots JSON NOT NULL, 
	extra_config JSON NOT NULL, 
	deadline TIMESTAMP WITH TIME ZONE NOT NULL, 
	status VARCHAR(20) NOT NULL, 
	notified_3h BOOLEAN NOT NULL, 
	notified_1h BOOLEAN NOT NULL, 
	notified_10m BOOLEAN NOT NULL, 
	notified_closed BOOLEAN NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(room_id) REFERENCES rooms (id) ON DELETE CASCADE, 
	FOREIGN KEY(creator_id) REFERENCES users (id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS ix_events_room_id ON events (room_id);

CREATE TABLE IF NOT EXISTS push_subscriptions (
	id VARCHAR(36) NOT NULL, 
	user_id VARCHAR(36) NOT NULL, 
	endpoint TEXT NOT NULL, 
	p256dh TEXT NOT NULL, 
	auth TEXT NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE, 
	UNIQUE (endpoint)
);
CREATE INDEX IF NOT EXISTS ix_push_subscriptions_user_id ON push_subscriptions (user_id);

CREATE TABLE IF NOT EXISTS room_members (
	room_id VARCHAR(36) NOT NULL, 
	user_id VARCHAR(36) NOT NULL, 
	joined_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (room_id, user_id), 
	FOREIGN KEY(room_id) REFERENCES rooms (id) ON DELETE CASCADE, 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS schedule_exceptions (
	id VARCHAR(36) NOT NULL, 
	user_id VARCHAR(36) NOT NULL, 
	target_date DATE NOT NULL, 
	type VARCHAR(10) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_schedule_exception_user_date UNIQUE (user_id, target_date), 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS ix_schedule_exceptions_target_date ON schedule_exceptions (target_date);
CREATE INDEX IF NOT EXISTS ix_schedule_exceptions_user_id ON schedule_exceptions (user_id);

CREATE TABLE IF NOT EXISTS work_schedules (
	user_id VARCHAR(36) NOT NULL, 
	schedule_type VARCHAR(20) NOT NULL, 
	work_days JSON NOT NULL, 
	start_time TIME WITHOUT TIME ZONE NOT NULL, 
	end_time TIME WITHOUT TIME ZONE NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (user_id), 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS event_votes (
	id VARCHAR(36) NOT NULL, 
	event_id VARCHAR(36) NOT NULL, 
	user_id VARCHAR(36) NOT NULL, 
	selected_slots JSON NOT NULL, 
	extra_options JSON NOT NULL, 
	voted_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_event_vote_event_user UNIQUE (event_id, user_id), 
	FOREIGN KEY(event_id) REFERENCES events (id) ON DELETE CASCADE, 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS ix_event_votes_event_id ON event_votes (event_id);

CREATE TABLE IF NOT EXISTS nudge_logs (
	id VARCHAR(36) NOT NULL, 
	event_id VARCHAR(36) NOT NULL, 
	sender_id VARCHAR(36) NOT NULL, 
	target_user_id VARCHAR(36) NOT NULL, 
	nudged_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(event_id) REFERENCES events (id) ON DELETE CASCADE, 
	FOREIGN KEY(sender_id) REFERENCES users (id) ON DELETE CASCADE, 
	FOREIGN KEY(target_user_id) REFERENCES users (id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS ix_nudge_logs_event_id ON nudge_logs (event_id);

-- Supabase Data API(anon 키)로 직접 읽고 쓰는 것을 차단 (서버는 소유자 권한이라 영향 없음)
ALTER TABLE notification_logs ENABLE ROW LEVEL SECURITY;
ALTER TABLE rooms ENABLE ROW LEVEL SECURITY;
ALTER TABLE users ENABLE ROW LEVEL SECURITY;
ALTER TABLE daily_interrogations ENABLE ROW LEVEL SECURITY;
ALTER TABLE events ENABLE ROW LEVEL SECURITY;
ALTER TABLE push_subscriptions ENABLE ROW LEVEL SECURITY;
ALTER TABLE room_members ENABLE ROW LEVEL SECURITY;
ALTER TABLE schedule_exceptions ENABLE ROW LEVEL SECURITY;
ALTER TABLE work_schedules ENABLE ROW LEVEL SECURITY;
ALTER TABLE event_votes ENABLE ROW LEVEL SECURITY;
ALTER TABLE nudge_logs ENABLE ROW LEVEL SECURITY;
