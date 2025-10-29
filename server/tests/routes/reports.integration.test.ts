import request from 'supertest';
import { Express, Application } from 'express';
import { createApp } from '../../src/index';
import { createTestDatabase, cleanupTestDatabase } from '../utils/testDatabase';
import { DatabaseConnection } from '../../src/utils/database';
import { mockIngestRequest, mockIngestRequestBCG } from '../utils/fixtures';

describe('Reports API Integration', () => {
  let app: Application;
  let db: DatabaseConnection;

  beforeEach(async () => {
    // Create test app with fresh in-memory database for each test
    app = await createApp({
      dbUrl: `:memory:${Date.now()}`, // Unique database for each test
      dbType: 'sqlite',
      signingSecret: 'test-secret',
      logLevel: 'silent',
      pretty: false,
    });

    // Get database connection for test data setup
    db = await createTestDatabase();
  });

  afterAll(async () => {
    if (db) {
      await db.close();
    }
  });


  describe('GET /api/healthz', () => {
    it('should return health status', async () => {
      const response = await request(app)
        .get('/api/healthz')
        .expect(200);

      expect(response.body).toMatchObject({
        status: 'ok',
        database: 'connected',
      });
      expect(response.body.timestamp).toBeValidDate();
    });
  });

  describe('GET /api/reports', () => {
    it('should return empty list when no reports exist', async () => {
      const response = await request(app)
        .get('/api/reports')
        .expect(200);

      expect(response.body).toEqual({
        total: 0,
        items: [],
      });
    });

    it('should validate query parameters', async () => {
      const response = await request(app)
        .get('/api/reports?limit=invalid')
        .expect(400);

      expect(response.body.error).toBe('Validation failed');
      expect(response.body.details).toContain('limit: Limit must be between 1 and 100');
    });

    it('should apply limit and offset pagination', async () => {
      // First create some reports with unique hashes
      await request(app)
        .post('/api/reports/ingest-report')
        .set('X-Signature', 'test-secret')
        .send({...mockIngestRequest, contentHash: 'abcd01'})
        .expect(201);

      await request(app)
        .post('/api/reports/ingest-report')
        .set('X-Signature', 'test-secret')
        .send({...mockIngestRequestBCG, contentHash: 'abcd02'})
        .expect(201);

      // Test pagination
      const response = await request(app)
        .get('/api/reports?limit=1&offset=1')
        .expect(200);

      expect(response.body.total).toBe(2);
      expect(response.body.items).toHaveLength(1);
    });

    it('should filter by source', async () => {
      // Create reports from different sources with unique hashes
      await request(app)
        .post('/api/reports/ingest-report')
        .set('X-Signature', 'test-secret')
        .send({...mockIngestRequest, contentHash: 'abcd03'})
        .expect(201);

      await request(app)
        .post('/api/reports/ingest-report')
        .set('X-Signature', 'test-secret')
        .send({...mockIngestRequestBCG, contentHash: 'abcd04'})
        .expect(201);

      // Filter by source
      const response = await request(app)
        .get('/api/reports?source=BCG')
        .expect(200);

      expect(response.body.total).toBe(1);
      expect(response.body.items[0].source).toBe('BCG');
    });

    it('should search by query text', async () => {
      await request(app)
        .post('/api/reports/ingest-report')
        .set('X-Signature', 'test-secret')
        .send({...mockIngestRequest, contentHash: 'abcd05'})
        .expect(201);

      const response = await request(app)
        .get('/api/reports?q=Digital')
        .expect(200);

      expect(response.body.total).toBe(1);
      expect(response.body.items[0].title).toContain('Digital');
    });
  });

  describe('GET /api/reports/:id', () => {
    let reportId: number;

    beforeEach(async () => {
      const createResponse = await request(app)
        .post('/api/reports/ingest-report')
        .set('X-Signature', 'test-secret')
        .send({...mockIngestRequest, contentHash: `abcd${Date.now().toString(16).slice(-2)}`})
        .expect(201);

      reportId = createResponse.body.id;
    });

    it('should return report when found', async () => {
      const response = await request(app)
        .get(`/api/reports/${reportId}`)
        .expect(200);

      expect(response.body).toMatchObject({
        id: reportId,
        title: mockIngestRequest.title,
        source: mockIngestRequest.source,
        tldr: mockIngestRequest.tldr,
        takeaways: mockIngestRequest.takeaways,
        keyQuotes: mockIngestRequest.keyQuotes,
        tags: mockIngestRequest.tags,
        contentHash: expect.any(String),
      });
    });

    it('should return 404 when report not found', async () => {
      const response = await request(app)
        .get('/api/reports/999')
        .expect(404);

      expect(response.body.error).toBe('Report not found');
    });

    it('should validate ID parameter', async () => {
      const response = await request(app)
        .get('/api/reports/invalid')
        .expect(400);

      expect(response.body.error).toBe('Validation failed');
    });
  });

  describe('POST /api/reports/ingest-report', () => {
    it('should create new report with valid data and auth', async () => {
      const testData = {...mockIngestRequest, contentHash: 'abcd06'};
      
      const response = await request(app)
        .post('/api/reports/ingest-report')
        .set('X-Signature', 'test-secret')
        .send(testData)
        .expect(201);

      expect(response.body).toMatchObject({
        id: expect.any(Number),
        status: 'created',
      });
    });

    it('should return 401 without auth header', async () => {
      const response = await request(app)
        .post('/api/reports/ingest-report')
        .send(mockIngestRequest)
        .expect(401);

      expect(response.body.error).toContain('Unauthorized');
    });

    it('should return 401 with invalid auth', async () => {
      const response = await request(app)
        .post('/api/reports/ingest-report')
        .set('X-Signature', 'wrong-secret')
        .send(mockIngestRequest)
        .expect(401);

      expect(response.body.error).toContain('Unauthorized');
    });

    it('should validate request body', async () => {
      const invalidRequest = {
        ...mockIngestRequest,
        title: '', // Invalid: empty title
      };

      const response = await request(app)
        .post('/api/reports/ingest-report')
        .set('X-Signature', 'test-secret')
        .send(invalidRequest)
        .expect(400);

      expect(response.body.error).toBe('Validation failed');
    });

    it('should deduplicate reports with same content hash', async () => {
      const testData = {...mockIngestRequest, contentHash: 'abcd07'};
      
      // First ingestion
      const firstResponse = await request(app)
        .post('/api/reports/ingest-report')
        .set('X-Signature', 'test-secret')
        .send(testData)
        .expect(201);

      expect(firstResponse.body.status).toBe('created');

      // Second ingestion with same content hash
      const secondResponse = await request(app)
        .post('/api/reports/ingest-report')
        .set('X-Signature', 'test-secret')
        .send(testData)
        .expect(200);

      expect(secondResponse.body.status).toBe('deduplicated');
      expect(secondResponse.body.id).toBe(firstResponse.body.id);
    });

    it('should handle required fields validation', async () => {
      const incompleteRequest = {
        title: 'Test Report',
        // Missing required fields
      };

      const response = await request(app)
        .post('/api/reports/ingest-report')
        .set('X-Signature', 'test-secret')
        .send(incompleteRequest)
        .expect(400);

      expect(response.body.error).toBe('Validation failed');
      expect(response.body.details).toEqual(
        expect.arrayContaining([
          expect.stringContaining('source'),
          expect.stringContaining('tldr'),
          expect.stringContaining('takeaways'),
          expect.stringContaining('tags'),
          expect.stringContaining('contentHash'),
        ])
      );
    });
  });

  describe('Error handling', () => {
    it('should return 404 for unknown routes', async () => {
      const response = await request(app)
        .get('/api/unknown-endpoint')
        .expect(404);

      expect(response.body.error).toBe('Not found');
    });

    it('should handle malformed JSON', async () => {
      const response = await request(app)
        .post('/api/reports/ingest-report')
        .set('X-Signature', 'test-secret')
        .set('Content-Type', 'application/json')
        .send('{ invalid json }');

      // Express returns 400 for malformed JSON, but middleware might return 500
      expect([400, 500]).toContain(response.status);
    });
  });
});
