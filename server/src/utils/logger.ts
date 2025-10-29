import pino from 'pino';
import { pinoHttp } from 'pino-http';

export interface LoggerConfig {
  level?: string;
  pretty?: boolean;
  service?: string;
}

export function createLogger(config: LoggerConfig = {}): pino.Logger {
  const { level = 'info', pretty = false, service = 'reportlab-server' } = config;

  const options: pino.LoggerOptions = {
    level,
    base: {
      service,
      pid: process.pid,
    },
    timestamp: pino.stdTimeFunctions.isoTime,
  };

  // Pretty printing for development
  if (pretty && process.env.NODE_ENV !== 'production') {
    options.transport = {
      target: 'pino-pretty',
      options: {
        colorize: true,
        ignore: 'pid,hostname',
        translateTime: 'SYS:standard',
      },
    };
  }

  return pino(options);
}

export function createHttpLogger(logger: pino.Logger): ReturnType<typeof pinoHttp> {
  return pinoHttp({
    logger,
    serializers: {
      req: (req) => ({
        method: req.method,
        url: req.url,
        headers: {
          'user-agent': req.headers['user-agent'],
          'content-type': req.headers['content-type'],
        },
      }),
      res: (res) => ({
        statusCode: res.statusCode,
      }),
    },
    customLogLevel: (req: any, res: any) => {
      if (res.statusCode >= 400) return 'error';
      if (res.statusCode >= 300) return 'warn';
      return 'info';
    },
    customSuccessMessage: (req: any, res: any) => {
      return `${req.method} ${req.url} - ${res.statusCode}`;
    },
    customErrorMessage: (req: any, res: any, error: any) => {
      return `${req.method} ${req.url} - ${res.statusCode} - ${error.message}`;
    },
  });
}
