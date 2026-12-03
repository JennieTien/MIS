-- NCCU Dorm Market：PostgreSQL schema（由 backend/export_schema.py 自動產生，請勿手動修改）
-- 來源：backend/models.py。主鍵、外鍵、索引、CHECK 限制與部分唯一索引都由模型定義。

CREATE TABLE categories (
	id SERIAL NOT NULL, 
	name VARCHAR(50) NOT NULL, 
	slug VARCHAR(50) NOT NULL, 
	is_electric BOOLEAN NOT NULL, 
	section VARCHAR(20) NOT NULL, 
	reference_price INTEGER, 
	sort INTEGER NOT NULL, 
	active BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (slug)
);

CREATE TABLE dropoff_slots (
	id SERIAL NOT NULL, 
	dorm_area VARCHAR(10) NOT NULL, 
	date DATE NOT NULL, 
	start_time VARCHAR(5) NOT NULL, 
	end_time VARCHAR(5) NOT NULL, 
	capacity INTEGER NOT NULL, 
	location VARCHAR(100) NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_dropoff_slots_capacity CHECK (capacity > 0)
);

CREATE TABLE email_codes (
	id SERIAL NOT NULL, 
	email VARCHAR(200) NOT NULL, 
	code_hash VARCHAR(128) NOT NULL, 
	expires_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	attempts INTEGER NOT NULL, 
	used BOOLEAN NOT NULL, 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	PRIMARY KEY (id)
);

CREATE INDEX ix_email_codes_email ON email_codes (email);

CREATE TABLE openday_slots (
	id SERIAL NOT NULL, 
	date DATE NOT NULL, 
	start_time VARCHAR(5) NOT NULL, 
	end_time VARCHAR(5) NOT NULL, 
	capacity INTEGER NOT NULL, 
	location VARCHAR(100) NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_openday_slots_capacity CHECK (capacity > 0)
);

CREATE TABLE storage_slots (
	id SERIAL NOT NULL, 
	code VARCHAR(30) NOT NULL, 
	zone VARCHAR(10) NOT NULL, 
	area VARCHAR(50) NOT NULL, 
	active BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (code)
);

CREATE TABLE system_settings (
	key VARCHAR(60) NOT NULL, 
	value TEXT NOT NULL, 
	updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	PRIMARY KEY (key)
);

CREATE TABLE users (
	id SERIAL NOT NULL, 
	email VARCHAR(200) NOT NULL, 
	name VARCHAR(100) NOT NULL, 
	roles VARCHAR(100) NOT NULL, 
	dorm_area VARCHAR(10), 
	is_active BOOLEAN NOT NULL, 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	PRIMARY KEY (id)
);

CREATE UNIQUE INDEX ix_users_email ON users (email);

CREATE TABLE audit_logs (
	id SERIAL NOT NULL, 
	actor_id INTEGER, 
	action VARCHAR(50) NOT NULL, 
	item_id INTEGER, 
	from_status VARCHAR(30), 
	to_status VARCHAR(30), 
	detail TEXT NOT NULL, 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(actor_id) REFERENCES users (id)
);

CREATE INDEX ix_audit_logs_item_id ON audit_logs (item_id);

CREATE TABLE auth_tokens (
	id SERIAL NOT NULL, 
	token_hash VARCHAR(128) NOT NULL, 
	user_id INTEGER NOT NULL, 
	expires_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES users (id)
);

CREATE UNIQUE INDEX ix_auth_tokens_token_hash ON auth_tokens (token_hash);

CREATE TABLE items (
	id SERIAL NOT NULL, 
	seller_id INTEGER NOT NULL, 
	title VARCHAR(100) NOT NULL, 
	brand VARCHAR(60) NOT NULL, 
	model_number VARCHAR(60) NOT NULL, 
	category_id INTEGER, 
	listing_type VARCHAR(10) NOT NULL, 
	price INTEGER NOT NULL, 
	status VARCHAR(30) NOT NULL, 
	length_cm FLOAT, 
	width_cm FLOAT, 
	height_cm FLOAT, 
	dims_source VARCHAR(10), 
	seller_condition INTEGER, 
	usage_period VARCHAR(20), 
	has_manual BOOLEAN, 
	accessories VARCHAR(10), 
	function_status VARCHAR(20), 
	defects_note TEXT NOT NULL, 
	description TEXT NOT NULL, 
	description_source VARCHAR(30), 
	description_confirmed BOOLEAN NOT NULL, 
	grade VARCHAR(2), 
	function_test VARCHAR(20) NOT NULL, 
	storage_slot_id INTEGER, 
	planned_slot_id INTEGER, 
	stored_at TIMESTAMP WITHOUT TIME ZONE, 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_item_listing_type CHECK (listing_type IN ('sell','donate')), 
	CONSTRAINT ck_item_price CHECK (price >= 0 AND (listing_type = 'sell' OR price = 0)), 
	CONSTRAINT ck_item_status CHECK (status IN ('draft','pending_inspection','stored','available','reserved','sold','picked_up','rejected','donation','cancelled')), 
	CONSTRAINT ck_item_dims_positive CHECK ((length_cm IS NULL OR length_cm > 0) AND (width_cm IS NULL OR width_cm > 0) AND (height_cm IS NULL OR height_cm > 0)), 
	CONSTRAINT ck_item_seller_condition CHECK (seller_condition IS NULL OR seller_condition BETWEEN 1 AND 5), 
	FOREIGN KEY(seller_id) REFERENCES users (id), 
	FOREIGN KEY(category_id) REFERENCES categories (id), 
	FOREIGN KEY(storage_slot_id) REFERENCES storage_slots (id), 
	FOREIGN KEY(planned_slot_id) REFERENCES storage_slots (id)
);

CREATE INDEX ix_items_seller_id ON items (seller_id);

CREATE INDEX ix_items_status ON items (status);

CREATE UNIQUE INDEX uq_item_slot_in_use ON items (storage_slot_id) WHERE storage_slot_id IS NOT NULL AND status IN ('stored','available','reserved');

CREATE TABLE notifications (
	id SERIAL NOT NULL, 
	user_id INTEGER, 
	title VARCHAR(100) NOT NULL, 
	body TEXT NOT NULL, 
	read BOOLEAN NOT NULL, 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES users (id)
);

CREATE INDEX ix_notifications_user_id ON notifications (user_id);

CREATE TABLE qr_tokens (
	id SERIAL NOT NULL, 
	token VARCHAR(64) NOT NULL, 
	purpose VARCHAR(10) NOT NULL, 
	ref_id INTEGER NOT NULL, 
	user_id INTEGER NOT NULL, 
	status VARCHAR(10) NOT NULL, 
	used_at TIMESTAMP WITHOUT TIME ZONE, 
	used_by INTEGER, 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_qr_purpose CHECK (purpose IN ('dropoff','pickup')), 
	CONSTRAINT ck_qr_status CHECK (status IN ('active','used','revoked')), 
	FOREIGN KEY(user_id) REFERENCES users (id), 
	FOREIGN KEY(used_by) REFERENCES users (id)
);

CREATE UNIQUE INDEX ix_qr_tokens_token ON qr_tokens (token);

CREATE TABLE reminder_logs (
	id SERIAL NOT NULL, 
	kind VARCHAR(30) NOT NULL, 
	ref_key VARCHAR(120) NOT NULL, 
	user_id INTEGER, 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES users (id)
);

CREATE UNIQUE INDEX uq_reminder_kind_key ON reminder_logs (kind, ref_key);

CREATE TABLE ai_analyses (
	id SERIAL NOT NULL, 
	item_id INTEGER NOT NULL, 
	kind VARCHAR(20) NOT NULL, 
	provider VARCHAR(50) NOT NULL, 
	is_demo BOOLEAN NOT NULL, 
	result_json TEXT NOT NULL, 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(item_id) REFERENCES items (id)
);

CREATE INDEX ix_ai_analyses_item_id ON ai_analyses (item_id);

CREATE TABLE dropoff_appointments (
	id SERIAL NOT NULL, 
	item_id INTEGER NOT NULL, 
	seller_id INTEGER NOT NULL, 
	slot_id INTEGER NOT NULL, 
	status VARCHAR(20) NOT NULL, 
	checked_in_at TIMESTAMP WITHOUT TIME ZONE, 
	checked_in_by INTEGER, 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_dropoff_status CHECK (status IN ('booked','checked_in','cancelled')), 
	FOREIGN KEY(item_id) REFERENCES items (id), 
	FOREIGN KEY(seller_id) REFERENCES users (id), 
	FOREIGN KEY(slot_id) REFERENCES dropoff_slots (id), 
	FOREIGN KEY(checked_in_by) REFERENCES users (id)
);

CREATE INDEX ix_dropoff_appointments_item_id ON dropoff_appointments (item_id);

CREATE UNIQUE INDEX uq_dropoff_item_open ON dropoff_appointments (item_id) WHERE status IN ('booked','checked_in');

CREATE TABLE inspections (
	id SERIAL NOT NULL, 
	item_id INTEGER NOT NULL, 
	staff_id INTEGER NOT NULL, 
	length_cm FLOAT, 
	width_cm FLOAT, 
	height_cm FLOAT, 
	photos_match BOOLEAN NOT NULL, 
	function_test VARCHAR(20) NOT NULL, 
	test_notes TEXT NOT NULL, 
	grade VARCHAR(2), 
	result VARCHAR(10) NOT NULL, 
	notes TEXT NOT NULL, 
	suggestion VARCHAR(20), 
	storage_slot_id INTEGER, 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(item_id) REFERENCES items (id), 
	FOREIGN KEY(staff_id) REFERENCES users (id), 
	FOREIGN KEY(storage_slot_id) REFERENCES storage_slots (id)
);

CREATE INDEX ix_inspections_item_id ON inspections (item_id);

CREATE TABLE item_photos (
	id SERIAL NOT NULL, 
	item_id INTEGER NOT NULL, 
	path VARCHAR(200) NOT NULL, 
	kind VARCHAR(10) NOT NULL, 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(item_id) REFERENCES items (id)
);

CREATE INDEX ix_item_photos_item_id ON item_photos (item_id);

CREATE TABLE reservations (
	id SERIAL NOT NULL, 
	item_id INTEGER NOT NULL, 
	buyer_id INTEGER NOT NULL, 
	status VARCHAR(20) NOT NULL, 
	pickup_slot_id INTEGER, 
	channel VARCHAR(10) NOT NULL, 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	handed_over_at TIMESTAMP WITHOUT TIME ZONE, 
	handed_over_by INTEGER, 
	completed_at TIMESTAMP WITHOUT TIME ZONE, 
	cancelled_at TIMESTAMP WITHOUT TIME ZONE, 
	cancel_reason VARCHAR(200) NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_reservation_status CHECK (status IN ('active','handed_over','completed','cancelled','no_show')), 
	CONSTRAINT ck_reservation_channel CHECK (channel IN ('online','walkin')), 
	FOREIGN KEY(item_id) REFERENCES items (id), 
	FOREIGN KEY(buyer_id) REFERENCES users (id), 
	FOREIGN KEY(pickup_slot_id) REFERENCES openday_slots (id), 
	FOREIGN KEY(handed_over_by) REFERENCES users (id)
);

CREATE INDEX ix_reservations_buyer_id ON reservations (buyer_id);

CREATE INDEX ix_reservations_item_id ON reservations (item_id);

CREATE UNIQUE INDEX uq_reservation_item_open ON reservations (item_id) WHERE status IN ('active','handed_over');

CREATE TABLE mock_payments (
	id SERIAL NOT NULL, 
	reservation_id INTEGER NOT NULL, 
	amount INTEGER NOT NULL, 
	status VARCHAR(20) NOT NULL, 
	method VARCHAR(20) NOT NULL, 
	payer_id INTEGER, 
	note VARCHAR(200) NOT NULL, 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	refunded_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_payment_amount CHECK (amount >= 0), 
	FOREIGN KEY(reservation_id) REFERENCES reservations (id), 
	FOREIGN KEY(payer_id) REFERENCES users (id)
);

CREATE INDEX ix_mock_payments_reservation_id ON mock_payments (reservation_id);

CREATE UNIQUE INDEX uq_payment_reservation_paid ON mock_payments (reservation_id) WHERE status IN ('mock_paid','mock_recorded');
