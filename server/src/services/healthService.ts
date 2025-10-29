import { DatabaseConnection, testDatabaseConnection } from '../utils/database';
import { HealthResponse } from '../schema/validators';
import { Logger } from 'pino';

export interface HealthService {
  checkHealth(): Promise<HealthResponse>;
}

export class DatabaseHealthService implements HealthService {
  constructor(
    private readonly db: DatabaseConnection,
    private readonly logger?: Logger
  ) {}

  async checkHealth(): Promise<HealthResponse> {
    this.logger?.debug('Performing health check');
    
    try {
      // Test database connectivity
      const isDbConnected = await testDatabaseConnection(this.db);
      
      if (!isDbConnected) {
        this.logger?.error('Database connectivity check failed');
        throw new Error('Database is not connected');
      }
      
      const response: HealthResponse = {
        status: 'ok',
        database: 'connected',
        timestamp: new Date().toISOString(),
      };
      
      this.logger?.debug(response, 'Health check successful');
      return response;
    } catch (error) {
      this.logger?.error({ error }, 'Health check failed');
      throw error;
    }
  }
}

