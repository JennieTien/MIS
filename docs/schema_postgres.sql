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

CREATE TABLE reviewer_login_attempts (
	id SERIAL NOT NULL, 
	ip VARCHAR(64) NOT NULL, 
	account VARCHAR(60) NOT NULL, 
	success BOOLEAN NOT NULL, 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	PRIMARY KEY (id)
);

CREATE INDEX ix_reviewer_login_attempts_created_at ON reviewer_login_attempts (created_at);

CREATE INDEX ix_reviewer_login_attempts_ip ON reviewer_login_attempts (ip);

CREATE TABLE reviewer_sessions (
	id SERIAL NOT NULL, 
	token_hash VARCHAR(128) NOT NULL, 
	account VARCHAR(60) NOT NULL, 
	credential_fp VARCHAR(64) NOT NULL, 
	ip VARCHAR(64) NOT NULL, 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	expires_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	PRIMARY KEY (id)
);

CREATE UNIQUE INDEX ix_reviewer_sessions_token_hash ON reviewer_sessions (token_hash);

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
	actor_label VARCHAR(60) NOT NULL, 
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

CREATE TABLE cart_rental_settings (
	id SERIAL NOT NULL, 
	enabled BOOLEAN NOT NULL, 
	max_dimension_threshold_cm FLOAT, 
	volume_threshold_cm3 FLOAT, 
	rental_location_name VARCHAR(100) NOT NULL, 
	rental_location_address VARCHAR(200) NOT NULL, 
	rental_method TEXT NOT NULL, 
	opening_hours VARCHAR(200) NOT NULL, 
	rental_notes TEXT NOT NULL, 
	updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updated_by INTEGER, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_cart_max_dim CHECK (max_dimension_threshold_cm IS NULL OR max_dimension_threshold_cm > 0), 
	CONSTRAINT ck_cart_volume CHECK (volume_threshold_cm3 IS NULL OR volume_threshold_cm3 > 0), 
	FOREIGN KEY(updated_by) REFERENCES users (id)
);

CREATE TABLE items (
	id SERIAL NOT NULL, 
	seller_id INTEGER NOT NULL, 
	title VARCHAR(100) NOT NULL, 
	brand VARCHAR(60) NOT NULL, 
	model_number VARCHAR(60) NOT NULL, 
	category_id INTEGER, 
	listing_type VARCHAR(10) NOT NULL, 
	price INTEGER NOT NULL, 
	original_price INTEGER, 
	status VARCHAR(30) NOT NULL, 
	length_cm FLOAT, 
	width_cm FLOAT, 
	height_cm FLOAT, 
	dims_source VARCHAR(20), 
	measurement_method VARCHAR(20), 
	measurement_status VARCHAR(15) DEFAULT 'not_measured' NOT NULL, 
	measured_at TIMESTAMP WITHOUT TIME ZONE, 
	seller_condition INTEGER, 
	usage_period VARCHAR(20), 
	has_manual BOOLEAN, 
	accessories VARCHAR(10), 
	function_status VARCHAR(20), 
	defects_note TEXT NOT NULL, 
	description TEXT NOT NULL, 
	description_source VARCHAR(30), 
	description_confirmed BOOLEAN NOT NULL, 
	general_description TEXT DEFAULT '' NOT NULL, 
	marketing_description TEXT DEFAULT '' NOT NULL, 
	marketing_description_source VARCHAR(30), 
	marketing_description_updated_at TIMESTAMP WITHOUT TIME ZONE, 
	description_type VARCHAR(10) DEFAULT 'general' NOT NULL, 
	grade VARCHAR(2), 
	function_test VARCHAR(20) NOT NULL, 
	storage_slot_id INTEGER, 
	planned_slot_id INTEGER, 
	stored_at TIMESTAMP WITHOUT TIME ZONE, 
	listed_at TIMESTAMP WITHOUT TIME ZONE, 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_item_listing_type CHECK (listing_type IN ('sell','donate')), 
	CONSTRAINT ck_item_price CHECK (price >= 0 AND (listing_type = 'sell' OR price = 0)), 
	CONSTRAINT ck_item_status CHECK (status IN ('draft','pending_review','revision_requested','review_rejected','listed','stored','available','reserved','sold','picked_up','rejected','donation','cancelled')), 
	CONSTRAINT ck_item_dims_positive CHECK ((length_cm IS NULL OR length_cm > 0) AND (width_cm IS NULL OR width_cm > 0) AND (height_cm IS NULL OR height_cm > 0)), 
	CONSTRAINT ck_item_seller_condition CHECK (seller_condition IS NULL OR seller_condition BETWEEN 1 AND 5), 
	CONSTRAINT ck_item_description_type CHECK (description_type IN ('general','marketing')), 
	CONSTRAINT ck_item_measurement_method CHECK (measurement_method IS NULL OR measurement_method IN ('manual','mobile_ar','mobile_photo')), 
	CONSTRAINT ck_item_measurement_status CHECK (measurement_status IN ('not_measured','completed','failed')), 
	CONSTRAINT ck_item_measurement_dims CHECK ((measurement_status = 'completed') = (length_cm IS NOT NULL AND width_cm IS NOT NULL AND height_cm IS NOT NULL)), 
	CONSTRAINT ck_item_measurement_manual_time CHECK (measurement_method IS NULL OR measurement_method <> 'manual' OR measured_at IS NULL), 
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

CREATE TABLE product_reviews (
	id SERIAL NOT NULL, 
	item_id INTEGER NOT NULL, 
	seller_id INTEGER NOT NULL, 
	round INTEGER NOT NULL, 
	status VARCHAR(20) NOT NULL, 
	seller_note TEXT NOT NULL, 
	snapshot_json TEXT NOT NULL, 
	reviewer_account VARCHAR(60), 
	comment TEXT NOT NULL, 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	reviewed_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_review_status CHECK (status IN ('pending','approved','rejected','revision_requested','withdrawn')), 
	CONSTRAINT ck_review_decided_by CHECK (status NOT IN ('approved','rejected','revision_requested') OR (reviewer_account IS NOT NULL AND reviewed_at IS NOT NULL)), 
	CONSTRAINT ck_review_comment_required CHECK (status NOT IN ('rejected','revision_requested') OR length(trim(comment)) > 0), 
	FOREIGN KEY(item_id) REFERENCES items (id), 
	FOREIGN KEY(seller_id) REFERENCES users (id)
);

CREATE INDEX ix_product_reviews_item_id ON product_reviews (item_id);

CREATE INDEX ix_product_reviews_seller_id ON product_reviews (seller_id);

CREATE INDEX ix_product_reviews_status ON product_reviews (status);

CREATE UNIQUE INDEX uq_review_item_pending ON product_reviews (item_id) WHERE status = 'pending';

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

CREATE TABLE review_conversations (
	id SERIAL NOT NULL, 
	item_id INTEGER NOT NULL, 
	seller_id INTEGER NOT NULL, 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	last_message_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	UNIQUE (item_id), 
	FOREIGN KEY(item_id) REFERENCES items (id), 
	FOREIGN KEY(seller_id) REFERENCES users (id)
);

CREATE INDEX ix_review_conversations_seller_id ON review_conversations (seller_id);

CREATE TABLE reviewer_notifications (
	id SERIAL NOT NULL, 
	item_id INTEGER, 
	kind VARCHAR(20) NOT NULL, 
	title VARCHAR(100) NOT NULL, 
	body TEXT NOT NULL, 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	read_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	FOREIGN KEY(item_id) REFERENCES items (id)
);

CREATE INDEX ix_reviewer_notifications_item_id ON reviewer_notifications (item_id);

CREATE TABLE checkin_tokens (
	id SERIAL NOT NULL, 
	token VARCHAR(64) NOT NULL, 
	item_id INTEGER NOT NULL, 
	seller_id INTEGER NOT NULL, 
	review_id INTEGER, 
	status VARCHAR(10) NOT NULL, 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	used_at TIMESTAMP WITHOUT TIME ZONE, 
	revoked_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_checkin_token_status CHECK (status IN ('active','used','revoked')), 
	FOREIGN KEY(item_id) REFERENCES items (id), 
	FOREIGN KEY(seller_id) REFERENCES users (id), 
	FOREIGN KEY(review_id) REFERENCES product_reviews (id)
);

CREATE INDEX ix_checkin_tokens_item_id ON checkin_tokens (item_id);

CREATE UNIQUE INDEX ix_checkin_tokens_token ON checkin_tokens (token);

CREATE UNIQUE INDEX uq_checkin_token_item_active ON checkin_tokens (item_id) WHERE status = 'active';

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

CREATE TABLE review_history (
	id SERIAL NOT NULL, 
	item_id INTEGER NOT NULL, 
	review_id INTEGER, 
	action VARCHAR(30) NOT NULL, 
	actor_role VARCHAR(10) NOT NULL, 
	actor_user_id INTEGER, 
	actor_account VARCHAR(60), 
	from_status VARCHAR(30), 
	to_status VARCHAR(30), 
	comment TEXT NOT NULL, 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_review_history_role CHECK (actor_role IN ('seller','reviewer','admin','system')), 
	FOREIGN KEY(item_id) REFERENCES items (id), 
	FOREIGN KEY(review_id) REFERENCES product_reviews (id), 
	FOREIGN KEY(actor_user_id) REFERENCES users (id)
);

CREATE INDEX ix_review_history_created_at ON review_history (created_at);

CREATE INDEX ix_review_history_item_id ON review_history (item_id);

CREATE TABLE review_messages (
	id SERIAL NOT NULL, 
	conversation_id INTEGER NOT NULL, 
	item_id INTEGER NOT NULL, 
	sender_role VARCHAR(10) NOT NULL, 
	sender_user_id INTEGER, 
	sender_account VARCHAR(60), 
	body TEXT NOT NULL, 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	read_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_review_message_sender CHECK ((sender_role = 'seller' AND sender_user_id IS NOT NULL) OR (sender_role = 'reviewer' AND sender_account IS NOT NULL)), 
	CONSTRAINT ck_review_message_body CHECK (length(trim(body)) > 0), 
	FOREIGN KEY(conversation_id) REFERENCES review_conversations (id), 
	FOREIGN KEY(item_id) REFERENCES items (id), 
	FOREIGN KEY(sender_user_id) REFERENCES users (id)
);

CREATE INDEX ix_review_messages_conversation_id ON review_messages (conversation_id);

CREATE INDEX ix_review_messages_item_id ON review_messages (item_id);

CREATE TABLE warehouse_checkin_records (
	id SERIAL NOT NULL, 
	item_id INTEGER NOT NULL, 
	seller_id INTEGER NOT NULL, 
	token_id INTEGER NOT NULL, 
	gate_id VARCHAR(30) NOT NULL, 
	status VARCHAR(10) NOT NULL, 
	scanned_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	scanned_by INTEGER, 
	confirmed_at TIMESTAMP WITHOUT TIME ZONE, 
	confirmed_by INTEGER, 
	storage_slot_id INTEGER, 
	note VARCHAR(200) NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_checkin_record_status CHECK (status IN ('arrived','confirmed','cancelled')), 
	FOREIGN KEY(item_id) REFERENCES items (id), 
	FOREIGN KEY(seller_id) REFERENCES users (id), 
	UNIQUE (token_id), 
	FOREIGN KEY(token_id) REFERENCES checkin_tokens (id), 
	FOREIGN KEY(scanned_by) REFERENCES users (id), 
	FOREIGN KEY(confirmed_by) REFERENCES users (id), 
	FOREIGN KEY(storage_slot_id) REFERENCES storage_slots (id)
);

CREATE INDEX ix_warehouse_checkin_records_item_id ON warehouse_checkin_records (item_id);

CREATE UNIQUE INDEX uq_checkin_record_item_arrived ON warehouse_checkin_records (item_id) WHERE status = 'arrived';

CREATE TABLE gate_access_logs (
	id SERIAL NOT NULL, 
	gate_id VARCHAR(30) NOT NULL, 
	result VARCHAR(10) NOT NULL, 
	reason VARCHAR(200) NOT NULL, 
	token_id INTEGER, 
	item_id INTEGER, 
	seller_id INTEGER, 
	checkin_record_id INTEGER, 
	controller VARCHAR(20) NOT NULL, 
	opened BOOLEAN NOT NULL, 
	scanned_by INTEGER, 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_gate_result CHECK (result IN ('granted','denied')), 
	CONSTRAINT ck_gate_open_only_granted CHECK (opened = false OR result = 'granted'), 
	FOREIGN KEY(token_id) REFERENCES checkin_tokens (id), 
	FOREIGN KEY(item_id) REFERENCES items (id), 
	FOREIGN KEY(seller_id) REFERENCES users (id), 
	FOREIGN KEY(checkin_record_id) REFERENCES warehouse_checkin_records (id), 
	FOREIGN KEY(scanned_by) REFERENCES users (id)
);

CREATE INDEX ix_gate_access_logs_created_at ON gate_access_logs (created_at);

CREATE INDEX ix_gate_access_logs_item_id ON gate_access_logs (item_id);

CREATE TABLE warehouse_inventory (
	id SERIAL NOT NULL, 
	item_id INTEGER NOT NULL, 
	seller_id INTEGER NOT NULL, 
	checkin_record_id INTEGER, 
	storage_slot_id INTEGER NOT NULL, 
	status VARCHAR(10) NOT NULL, 
	stored_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	stored_by INTEGER, 
	released_at TIMESTAMP WITHOUT TIME ZONE, 
	release_reason VARCHAR(50) NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_inventory_status CHECK (status IN ('in_stock','released')), 
	FOREIGN KEY(item_id) REFERENCES items (id), 
	FOREIGN KEY(seller_id) REFERENCES users (id), 
	UNIQUE (checkin_record_id), 
	FOREIGN KEY(checkin_record_id) REFERENCES warehouse_checkin_records (id), 
	FOREIGN KEY(storage_slot_id) REFERENCES storage_slots (id), 
	FOREIGN KEY(stored_by) REFERENCES users (id)
);

CREATE INDEX ix_warehouse_inventory_item_id ON warehouse_inventory (item_id);

CREATE UNIQUE INDEX uq_inventory_item_in_stock ON warehouse_inventory (item_id) WHERE status = 'in_stock';

CREATE UNIQUE INDEX uq_inventory_slot_in_stock ON warehouse_inventory (storage_slot_id) WHERE status = 'in_stock';
