# ReportLab Makefile
.PHONY: dev test typecheck lint seed install clean

# Development
dev:
	cd server && npm run dev

# Install dependencies
install:
	cd server && npm install

# Run tests
test:
	cd server && npm test

# Type checking
typecheck:
	cd server && npm run typecheck

# Linting
lint:
	cd server && npm run lint

lint-fix:
	cd server && npm run lint:fix

# Database operations
seed:
	cd server && npm run seed

# Clean up
clean:
	cd server && rm -rf node_modules dist coverage
	cd scripts && rm -rf __pycache__ .pytest_cache

# Build
build:
	cd server && npm run build

# Start production server
start:
	cd server && npm start

# Python pipeline setup
python-setup:
	cd scripts && pip install -r requirements.txt

# Run Python pipeline
pipeline:
	cd scripts && python run_pipeline.py

# Run Python backfill
backfill:
	cd scripts && python backfill.py

# Full setup
setup: install python-setup
	@echo "Setup complete! Run 'make dev' to start development server."

# Health check
health:
	curl -f http://localhost:5173/api/healthz || echo "Server not running"

# Show help
help:
	@echo "Available commands:"
	@echo "  dev         - Start development server"
	@echo "  test        - Run tests"
	@echo "  typecheck   - Run TypeScript type checking"
	@echo "  lint        - Run linting"
	@echo "  seed        - Seed database with sample data"
	@echo "  build       - Build for production"
	@echo "  setup       - Install all dependencies"
	@echo "  pipeline    - Run Python data pipeline"
	@echo "  health      - Check if server is running"

