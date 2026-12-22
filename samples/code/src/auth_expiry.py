"""Nightly letters for authorizations that are about to expire."""


def expiring_auths(conn, cutoff):
    return conn.execute(
        "SELECT AUTH_ID, AUTH_EXPIRY_DT FROM UM_AUTH WHERE AUTH_EXPIRY_DT < :cutoff",
        {"cutoff": cutoff},
    )


def send_expiry_letters(conn, mailer, cutoff):
    for row in expiring_auths(conn, cutoff):
        mailer.send("auth-expiring", row)
