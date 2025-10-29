# ReportLab

*A full‑stack web application for aggregating, summarizing, and sharing business reports from leading consulting firms.*

> **Build philosophy:** backend‑first, contract‑driven development with automated tests and examples.

---

## 🚀 Quick Start

```bash
# Clone and setup
git clone <repository-url>
cd reportlab
make setup

# Start development server
make dev

# In another terminal, seed some data
make seed

# Visit the API
curl http://localhost:5173/api/healthz
```

---

## 📊 Status

[![Backend CI](https://github.com/your-org/reportlab/workflows/Backend%20CI/badge.svg)](https://github.com/your-org/reportlab/actions)
[![Tests](https://img.shields.io/badge/tests-41%20passing-brightgreen.svg)](#testing)
[![TypeScript](https://img.shields.io/badge/TypeScript-100%25-blue.svg)](#)

**✅ Completed:**
- ✅ Backend API with Express + TypeScript
- ✅ SQLite/PostgreSQL database with migrations
- ✅ OpenAPI 3.1 specification with request validation
- ✅ Authentication middleware (API key/HMAC)
- ✅ Comprehensive test suite (unit + integration + contract)
- ✅ CI/CD with GitHub Actions
- ✅ Structured logging with Pino
- ✅ Rate limiting and security headers
- ✅ Python pipeline (collector, parser, summarizer, sync)
- ✅ AI-powered content summarization with OpenAI
- ✅ Automated data collection from consulting firms
- ✅ Content quality assessment and deduplication

**🔄 In Progress:**
- 🔄 Frontend React application

---

## 🏗️ Architecture

```
McKinsey → BCG → Bain → Vogue Business
    ↓
collector.py (scrape URLs)
    ↓
parser.py (extract + normalise text)
    ↓
summarizer.py (AI summaries + quality checks)
    ↓
sync_to_reports.py (local upsert)
    ↓
sync_to_supabase.py (upload to cloud)
    ↓
Cloud Database (PostgreSQL / Supabase)
    ↓
Backend API (Node.js + Express)
    ↓
Frontend (React) [Coming Soon]
```

---

## 🛠️ Development

### Prerequisites

- Node.js 18+ 
- npm 9+
- Python 3.11+ (for pipeline scripts)
- Make (optional, for convenience commands)

### Environment Setup

Copy the example environment file and customize:

```bash
# Server environment
cp server/env.example server/.env
```

Edit `server/.env`:
```bash
NODE_ENV=development
PORT=5173
DATABASE_URL=file:../data/reports.db
API_SIGNING_SECRET=your-secure-secret-here
CORS_ORIGIN=http://localhost:5173
```

### Available Commands

```bash
make dev         # Start development server
make test        # Run test suite
make typecheck   # TypeScript type checking
make lint        # Run ESLint
make seed        # Populate database with sample data
make build       # Build for production
make health      # Check server status
```

### Database

The application uses SQLite for development and PostgreSQL for production. The database schema includes:

- **raw_reports**: Discovered URLs and crawl status
- **parsed_reports**: Cleaned, normalised text  
- **summaries**: AI-generated summaries with quality scores
- **reports**: Public API shape for frontend consumption

Schema is automatically created on startup. Run `make seed` to populate with sample data.

---

## 🔌 API Reference

### Base URL
- Development: `http://localhost:5173/api`

### Authentication
Protected endpoints require `X-Signature` header with API key.

### Endpoints

#### Health Check
```http
GET /api/healthz
```

#### List Reports
```http
GET /api/reports?source=McKinsey&limit=10&offset=0&q=AI
```

#### Get Report
```http
GET /api/reports/{id}
```

#### Ingest Report (Protected)
```http
POST /api/reports/ingest-report
X-Signature: your-api-key
Content-Type: application/json

{
  "title": "GenAI in Consulting 2025",
  "source": "McKinsey",
  "tldr": "AI adoption accelerating across consulting firms",
  "takeaways": ["75% of firms using AI", "ROI up 40%"],
  "keyQuotes": ["AI is the new normal"],
  "tags": ["AI", "Consulting"],
  "contentHash": "abc123def456"
}
```

### OpenAPI Specification

Full API documentation is available in `server/src/schema/openapi.yaml`.

---

## 🧪 Testing

The project maintains 100% test coverage with three types of tests:

### Unit Tests
```bash
npm test tests/services/
```

### Integration Tests  
```bash
npm test tests/routes/
```

### Contract Tests
```bash
npm test tests/schema/
```

### Test Structure
- **Unit tests**: Service layer business logic
- **Integration tests**: Full HTTP request/response cycle
- **Contract tests**: OpenAPI schema validation

All tests use isolated in-memory databases for fast, reliable execution.

---

## 🚀 Deployment

### Environment Variables (Production)

```bash
NODE_ENV=production
PORT=5173
PG_DATABASE_URL=postgres://user:pass@host:5432/reportlab
API_SIGNING_SECRET=secure-production-secret
CORS_ORIGIN=https://your-domain.com
```

### Docker Support (Coming Soon)

```bash
docker build -t reportlab .
docker run -p 5173:5173 reportlab
```

---

## 🔄 Python Pipeline

The data pipeline consists of several Python scripts:

```bash
# Setup Python environment
make python-setup

# Run incremental pipeline
make pipeline

# Run full backfill (past 12 months) 
make backfill
```

### Pipeline Components
- **collector.py**: Scrapes consulting firm websites for new reports
- **parser.py**: Extracts and normalizes text content
- **summarizer.py**: Generates AI summaries and quality scores
- **sync_to_reports.py**: Updates local database
- **sync_to_supabase.py**: Syncs to cloud database

Pipeline runs weekly via GitHub Actions and can be triggered manually.

---

## 📝 Contributing

1. **Fork** the repository
2. **Create** a feature branch (`git checkout -b feature/amazing-feature`)
3. **Add tests** for any new functionality
4. **Ensure** all tests pass (`make test`)
5. **Commit** changes (`git commit -m 'Add amazing feature'`)
6. **Push** to branch (`git push origin feature/amazing-feature`)
7. **Create** a Pull Request

### Code Quality Standards

- ✅ All tests must pass
- ✅ TypeScript strict mode compliance
- ✅ ESLint rules followed
- ✅ 100% test coverage for new code
- ✅ OpenAPI contract compliance

---

## 📄 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

---

## 🙏 Acknowledgments

- Built with [Express.js](https://expressjs.com/)
- Validation powered by [Zod](https://zod.dev/)
- Testing with [Jest](https://jestjs.io/)
- Logging via [Pino](https://getpino.io/)

---

## 📞 Support

- 📚 **Documentation**: [API Reference](#api-reference)
- 🐛 **Issues**: [GitHub Issues](https://github.com/your-org/reportlab/issues)
- 💬 **Discussions**: [GitHub Discussions](https://github.com/your-org/reportlab/discussions)

---

**Status**: ✅ Backend Complete | ✅ Pipeline Complete | ⏳ Frontend Coming Soon
