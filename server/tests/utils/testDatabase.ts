import { createDatabaseConnection, DatabaseConnection } from '../../src/utils/database';
import { createLogger } from '../../src/utils/logger';

export async function createTestDatabase(): Promise<DatabaseConnection> {
  // Create an in-memory SQLite database for testing
  const logger = createLogger({ level: 'silent' }); // Silent logger for tests
  
  return createDatabaseConnection({
    type: 'sqlite',
    url: ':memory:', // In-memory database
    logger,
  });
}

export async function cleanupTestDatabase(db: DatabaseConnection): Promise<void> {
  // Clear all data from test tables
  const tables = ['reports', 'summaries', 'parsed_reports', 'raw_reports'];
  
  for (const table of tables) {
    await db.run(`DELETE FROM ${table}`);
  }
}

