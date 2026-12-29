import argparse
import json
import os
from dataclasses import replace
from getpass import getpass

from backend.auth_service import bootstrap_admin
from backend.config import AppConfig, PROJECT_ROOT
from backend.database import connection_scope, initialize
from backend.http_server import create_server
from backend.security import validate_password


def load_catalog():
    catalog_path = PROJECT_ROOT / "public" / "data" / "catalog.json"
    with catalog_path.open("r", encoding="utf-8") as handle:
        catalog = json.load(handle)
    if not isinstance(catalog, dict) or not isinstance(catalog.get("courses"), list):
        raise RuntimeError("The generated source catalog is invalid.")
    return catalog


def create_admin(config):
    email = input("Administrator email: ").strip()
    password = getpass("Administrator password (12+ characters): ")
    validate_password(password)
    with connection_scope(config.database_path) as connection:
        user_id = bootstrap_admin(connection, email, password)
    print("Administrator account configured:", user_id)


def main():
    parser = argparse.ArgumentParser(description="Run the ScholarSync web application.")
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "4173")))
    parser.add_argument("--database", help="Override DATABASE_PATH for this run.")
    parser.add_argument(
        "--create-admin",
        action="store_true",
        help="Create or promote an administrator account using a hidden password prompt.",
    )
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")

    config = AppConfig.from_env()
    if args.database:
        config = replace(config, database_path=args.database)
    initialize(config.database_path)
    if args.create_admin:
        create_admin(config)
        return

    catalog = load_catalog()
    server = create_server(args.host, args.port, config, catalog)
    print(f"ScholarSync is listening at http://{args.host}:{args.port}/")
    print(f"SQLite database: {config.database_path}")
    print("AI provider:", "configured" if config.ai_api_key else "not configured")
    print("Paystack:", "configured" if config.paystack_secret_key else "not configured")
    if config.production:
        print("Production cookies require HTTPS; terminate TLS at a trusted reverse proxy.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping ScholarSync.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
