# StripMag → Ozon Sync

Service for bulk transfer and ongoing synchronization of product cards from StripMag supplier cabinet to Ozon marketplace.

## Quick start

```bash
cp .env.example .env
# Edit .env with your credentials

docker compose up --build -d
# Open http://localhost:8020
```

## Features

- Scrape product catalog from StripMag supplier cabinet
- Category mapping: StripMag → Ozon categories
- Batch upload products to Ozon via Seller API
- Ongoing sync: prices, stock, new products
- Web dashboard with full visibility

## Stack

- **FastAPI** + Jinja2 (async)
- **PostgreSQL** + SQLAlchemy 2.0 (async)
- **Playwright** for StripMag scraping
- **httpx** for Ozon API
- **Docker Compose**
