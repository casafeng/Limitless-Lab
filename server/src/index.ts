import express from 'express';
import cors from 'cors';
import helmet from 'helmet';
import rateLimit from 'express-rate-limit';
import { config } from 'dotenv';
import { createDatabaseConnection, DatabaseConfig } from './utils/database';
import { createLogger, createHttpLogger } from './utils/logger';
import { DatabaseReportRepository } from './repositories/reportRepository';
import { DatabaseReportService } from './services/reportService';
import { DatabaseHealthService } from './services/healthService';
import { createHealthRouter } from './routes/health';
import { createReportsRouter } from './routes/reports';

// Load environment variables
config();

export interface AppConfig {
  port?: number;
  dbUrl?: string;
  dbType?: 'sqlite' | 'postgres';
  signingSecret?: string;
  corsOrigin?: string;
  logLevel?: string;
  pretty?: boolean;
}

export async function createApp(appConfig: AppConfig = {}): Promise<express.Application> {
  // Configuration with defaults
  const config = {
    port: appConfig.port || parseInt(process.env.PORT || '5173', 10),
    dbUrl: appConfig.dbUrl || process.env.DATABASE_URL || 'file:../data/reports.db',
    dbType: (appConfig.dbType || 
      (process.env.DATABASE_URL?.startsWith('postgres') ? 'postgres' : 'sqlite')) as 'sqlite' | 'postgres',
    signingSecret: appConfig.signingSecret || process.env.API_SIGNING_SECRET || 'replace-me-in-production',
    corsOrigin: appConfig.corsOrigin || process.env.CORS_ORIGIN || 'http://localhost:5173',
    logLevel: appConfig.logLevel || process.env.LOG_LEVEL || 'info',
    pretty: appConfig.pretty !== undefined ? appConfig.pretty : process.env.NODE_ENV !== 'production',
  };

  // Create logger
  const logger = createLogger({
    level: config.logLevel,
    pretty: config.pretty,
    service: 'reportlab-server',
  });

  logger.info({ config: { ...config, signingSecret: '[REDACTED]' } }, 'Starting ReportLab server');

  // Create database connection
  const dbConfig: DatabaseConfig = {
    type: config.dbType,
    url: config.dbUrl,
    logger,
  };

  const db = await createDatabaseConnection(dbConfig);
  logger.info({ type: db.type }, 'Database connected');

  // Create repositories and services
  const reportRepository = new DatabaseReportRepository(db, logger);
  const reportService = new DatabaseReportService(reportRepository, logger);
  const healthService = new DatabaseHealthService(db, logger);

  // Create Express app
  const app = express();

  // Middleware
  app.use(helmet({
    contentSecurityPolicy: {
      directives: {
        defaultSrc: ["'self'"],
        styleSrc: ["'self'", "'unsafe-inline'"],
        scriptSrc: ["'self'"],
        imgSrc: ["'self'", "data:", "https:"],
      },
    },
  }));

  app.use(cors({
    origin: config.corsOrigin,
    credentials: true,
  }));

  // Rate limiting
  const limiter = rateLimit({
    windowMs: 15 * 60 * 1000, // 15 minutes
    max: 100, // limit each IP to 100 requests per windowMs
    message: 'Too many requests from this IP, please try again later.',
  });
  app.use(limiter);

  // Body parsing
  app.use(express.json({ limit: '10mb' }));
  app.use(express.urlencoded({ extended: true }));

  // HTTP logging
  app.use(createHttpLogger(logger));

  // Routes
  app.use('/api', createHealthRouter(healthService, logger));
  app.use('/api/reports', createReportsRouter({
    reportService,
    authConfig: { signingSecret: config.signingSecret, logger },
    logger,
  }));

  // 404 handler
  app.use('*', (req, res) => {
    res.status(404).json({
      error: 'Not found',
      path: req.originalUrl,
    });
  });

  // Error handler
  app.use((err: Error, req: express.Request, res: express.Response, next: express.NextFunction) => {
    logger.error({ err, req: { method: req.method, url: req.url } }, 'Unhandled error');
    
    res.status(500).json({
      error: 'Internal server error',
    });
  });

  return app;
}

// Start server if this file is run directly
if (require.main === module) {
  createApp()
    .then(app => {
      const port = parseInt(process.env.PORT || '5173', 10);
      
      app.listen(port, () => {
        console.log(`ReportLab server running on port ${port}`);
        console.log(`Health check: http://localhost:${port}/api/healthz`);
        console.log(`API docs: http://localhost:${port}/api/reports`);
      });
    })
    .catch(error => {
      console.error('Failed to start server:', error);
      process.exit(1);
    });
}

