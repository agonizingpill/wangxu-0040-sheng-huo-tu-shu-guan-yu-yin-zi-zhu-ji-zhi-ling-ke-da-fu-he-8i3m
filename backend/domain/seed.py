"""Simulated audio diagnostics and one configured library kiosk."""
def seed(conn):
    conn.execute(
        "INSERT INTO kiosks(code,branch,languages) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
        ("KIOSK-EAST", "East reading entrance", ["zh-CN", "en-GB"]),
    )
    with conn.cursor() as cursor:
        examples = []
        for i in range(48):
            noise = 24 + ((i * 7) % 51)
            speed = 103 + ((i * 13) % 101)
            onset = 200 + ((i * 23) % 171)
            repeated = i % 9 == 0
            understood = noise < 54 or (noise < 62 and speed < 135)
            examples.append((f"HIST-{i:03}", "zh-CN", speed, noise, onset, repeated, understood))
        cursor.executemany(
            "INSERT INTO training_trials(ref,locale,words_per_min,noise_db,onset_ms,repeat_prompt,understood) "
            "VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING", examples,
        )
