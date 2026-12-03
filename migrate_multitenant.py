import mysql.connector
import config


def get_conn():
    db_cfg = getattr(config, "DB", None) or getattr(config, "DB_CONFIG", None)
    return mysql.connector.connect(**db_cfg)


def column_exists(cur, table: str, col: str) -> bool:
    cur.execute(
        """
        SELECT COUNT(*)
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s AND COLUMN_NAME = %s
        """,
        (table, col),
    )
    return cur.fetchone()[0] > 0


def run():
    conn = get_conn()
    cur = conn.cursor()
    try:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS restaurants (
                id INT AUTO_INCREMENT PRIMARY KEY,
                slug VARCHAR(100) NOT NULL UNIQUE,
                name VARCHAR(150) NOT NULL,
                open_time TIME NOT NULL DEFAULT '11:00:00',
                last_booking_time TIME NOT NULL DEFAULT '20:30:00',
                close_time TIME NOT NULL DEFAULT '22:00:00',
                slot_duration_min INT NOT NULL DEFAULT 90,
                max_party_size INT NOT NULL DEFAULT 8,
                perk_min_party INT NOT NULL DEFAULT 6,
                perk_text VARCHAR(100) DEFAULT 'free appetizer',
                voice VARCHAR(100) NOT NULL DEFAULT 'en-US-AriaNeural',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )

        cur.execute(
            """
            INSERT INTO restaurants (
                id, slug, name, open_time, last_booking_time, close_time,
                slot_duration_min, max_party_size, perk_min_party, perk_text, voice
            )
            VALUES (1, 'maple-and-fig', 'Maple & Fig', '11:00:00', '20:30:00', '22:00:00', 90, 8, 6, 'free appetizer', 'en-US-AriaNeural')
            ON DUPLICATE KEY UPDATE name = VALUES(name)
            """
        )

        for tbl in ("dining_tables", "reservations", "menu_items", "calls"):
            if not column_exists(cur, tbl, "restaurant_id"):
                cur.execute(f"ALTER TABLE {tbl} ADD COLUMN restaurant_id INT NOT NULL DEFAULT 1")
                cur.execute(f"UPDATE {tbl} SET restaurant_id = 1 WHERE restaurant_id IS NULL OR restaurant_id = 0")
                cur.execute(f"ALTER TABLE {tbl} ADD INDEX idx_{tbl}_restaurant (restaurant_id)")

        conn.commit()
        print("Migration complete: restaurants table ready and existing rows assigned to restaurant_id=1.")
    finally:
        cur.close()
        conn.close()


if __name__ == "__main__":
    run()