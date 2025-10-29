import { Router, Request, Response } from 'express';
import { ReportService } from '../services/reportService';
import { validateQuery, validateParams, validateBody } from '../middleware/validation';
import { createAuthMiddleware, AuthConfig } from '../middleware/auth';
import {
  ListReportsQuerySchema,
  GetReportParamsSchema,
  IngestRequestSchema,
  ListReportsQuery,
  GetReportParams,
  IngestRequest,
} from '../schema/validators';
import { Logger } from 'pino';

export interface ReportsRouterConfig {
  reportService: ReportService;
  authConfig: AuthConfig;
  logger?: Logger;
}

export function createReportsRouter(config: ReportsRouterConfig): Router {
  const { reportService, authConfig, logger } = config;
  const router = Router();
  
  // Middleware
  const authMiddleware = createAuthMiddleware(authConfig);
  const validateListQuery = validateQuery(ListReportsQuerySchema as any, { logger });
  const validateReportParams = validateParams(GetReportParamsSchema as any, { logger });
  const validateIngestBody = validateBody(IngestRequestSchema, { logger });

  /**
   * GET /reports
   * List reports with optional filtering and pagination
   */
  router.get('/', validateListQuery, async (req: Request, res: Response) => {
    try {
      const query = req.query as unknown as ListReportsQuery;
      const result = await reportService.listReports(query);
      
      res.status(200).json(result);
    } catch (error) {
      logger?.error({ error, query: req.query }, 'Failed to list reports');
      res.status(500).json({
        error: 'Internal server error',
      });
    }
  });

  /**
   * GET /reports/:id
   * Get a single report by ID
   */
  router.get('/:id', validateReportParams, async (req: Request, res: Response) => {
    try {
      const params = req.params as unknown as GetReportParams;
      const report = await reportService.getReport(params.id);
      
      if (!report) {
        res.status(404).json({
          error: 'Report not found',
        });
        return;
      }
      
      res.status(200).json(report);
    } catch (error) {
      logger?.error({ error, params: req.params }, 'Failed to get report');
      res.status(500).json({
        error: 'Internal server error',
      });
    }
  });

  /**
   * POST /ingest-report
   * Ingest a new report (hash-based deduplication)
   * Requires authentication
   */
  router.post('/ingest-report', authMiddleware, validateIngestBody, async (req: Request, res: Response) => {
    try {
      const data = req.body as unknown as IngestRequest;
      const result = await reportService.ingestReport(data);
      
      const statusCode = result.status === 'created' ? 201 : 200;
      res.status(statusCode).json(result);
    } catch (error) {
      logger?.error({ error, body: req.body }, 'Failed to ingest report');
      res.status(500).json({
        error: 'Internal server error',
      });
    }
  });

  return router;
}
