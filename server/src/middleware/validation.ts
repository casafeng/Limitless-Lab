import { Request, Response, NextFunction } from 'express';
import { ZodSchema, ZodError } from 'zod';
import { Logger } from 'pino';

export interface ValidationConfig {
  logger?: Logger | undefined;
}

type ValidationTarget = 'body' | 'query' | 'params';

export function createValidationMiddleware<T>(
  schema: ZodSchema<T>,
  target: ValidationTarget = 'body',
  config: ValidationConfig = {}
) {
  const { logger } = config;

  return (req: Request, res: Response, next: NextFunction): void => {
    try {
      const data = req[target];
      const validatedData = schema.parse(data);
      
      // Replace the original data with validated/transformed data
      (req as any)[target] = validatedData;
      
      next();
    } catch (error) {
      if (error instanceof ZodError) {
        const errorDetails = error.errors.map(err => 
          `${err.path.join('.')}: ${err.message}`
        );
        
        logger?.warn({ 
          path: req.path, 
          target, 
          errors: errorDetails 
        }, 'Validation failed');
        
        res.status(400).json({
          error: 'Validation failed',
          details: errorDetails,
        });
      } else {
        logger?.error({ path: req.path, error }, 'Validation error');
        res.status(500).json({
          error: 'Internal validation error',
        });
      }
    }
  };
}

// Convenience functions for common validation patterns
export function validateBody<T>(schema: ZodSchema<T>, config?: ValidationConfig) {
  return createValidationMiddleware(schema, 'body', config);
}

export function validateQuery<T>(schema: ZodSchema<T>, config?: ValidationConfig) {
  return createValidationMiddleware(schema, 'query', config);
}

export function validateParams<T>(schema: ZodSchema<T>, config?: ValidationConfig) {
  return createValidationMiddleware(schema, 'params', config);
}
