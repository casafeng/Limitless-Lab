import { Router, Request, Response } from 'express';
import { HealthService } from '../services/healthService';
import { Logger } from 'pino';

export function createHealthRouter(healthService: HealthService, logger?: Logger): Router {
  const router = Router();

  /**
   * GET /healthz
   * Liveness & DB connectivity check
   */
  router.get('/healthz', async (req: Request, res: Response) => {
    try {
      const health = await healthService.checkHealth();
      res.status(200).json(health);
    } catch (error) {
      logger?.error({ error }, 'Health check failed');
      
      res.status(503).json({
        status: 'error',
        error: 'Service unavailable',
      });
    }
  });

  return router;
}

