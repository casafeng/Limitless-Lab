import { Request, Response, NextFunction } from 'express';
import crypto from 'crypto';
import { Logger } from 'pino';

export interface AuthConfig {
  signingSecret: string;
  logger?: Logger;
}

export function createAuthMiddleware(config: AuthConfig) {
  const { signingSecret, logger } = config;

  return (req: Request, res: Response, next: NextFunction): void => {
    const signature = req.headers['x-signature'] as string;
    
    if (!signature) {
      logger?.warn({ path: req.path }, 'Missing X-Signature header');
      res.status(401).json({ error: 'Unauthorized: Missing signature' });
      return;
    }

    try {
      // For simple API key auth, we'll just compare the signature directly
      // In production, you might want HMAC verification of the request body
      if (signature !== signingSecret) {
        logger?.warn({ path: req.path, signature }, 'Invalid signature');
        res.status(401).json({ error: 'Unauthorized: Invalid signature' });
        return;
      }

      logger?.debug({ path: req.path }, 'Authentication successful');
      next();
    } catch (error) {
      logger?.error({ path: req.path, error }, 'Authentication error');
      res.status(401).json({ error: 'Unauthorized: Authentication failed' });
    }
  };
}

export function createHMACAuthMiddleware(config: AuthConfig) {
  const { signingSecret, logger } = config;

  return (req: Request, res: Response, next: NextFunction): void => {
    const signature = req.headers['x-signature'] as string;
    
    if (!signature) {
      logger?.warn({ path: req.path }, 'Missing X-Signature header');
      res.status(401).json({ error: 'Unauthorized: Missing signature' });
      return;
    }

    try {
      // Get the raw body for HMAC verification
      const body = JSON.stringify(req.body);
      const expectedSignature = crypto
        .createHmac('sha256', signingSecret)
        .update(body)
        .digest('hex');

      // Use timing-safe comparison
      const providedSignature = signature.startsWith('sha256=') 
        ? signature.slice(7) 
        : signature;

      if (!crypto.timingSafeEqual(
        Buffer.from(expectedSignature, 'hex'),
        Buffer.from(providedSignature, 'hex')
      )) {
        logger?.warn({ path: req.path }, 'Invalid HMAC signature');
        res.status(401).json({ error: 'Unauthorized: Invalid signature' });
        return;
      }

      logger?.debug({ path: req.path }, 'HMAC authentication successful');
      next();
    } catch (error) {
      logger?.error({ path: req.path, error }, 'HMAC authentication error');
      res.status(401).json({ error: 'Unauthorized: Authentication failed' });
    }
  };
}

