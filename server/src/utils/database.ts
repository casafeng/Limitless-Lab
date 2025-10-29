import sqlite3 from 'sqlite3';
import { Pool } from 'pg';
import fs from 'fs';
import path from 'path';
import { Logger } from 'pino';

export interface DatabaseConfig {
  type: 'sqlite' | 'postgres';
  url: string;
  logger?: Logger;
}

export interface DatabaseConnection {
  type: 'sqlite' | 'postgres';
  sqlite?: sqlite3.Database;
  postgres?: Pool;
  query: (sql: string, params?: unknown[]) => Promise<unknown[]>;
  get: (sql: string, params?: unknown[]) => Promise<unknown | null>;
  run: (sql: string, params?: unknown[]) => Promise<{ changes: number; lastInsertRowid?: number }>;
  close: () => Promise<void>;
}

const SQL_SCHEMA = `
-- raw_reports: discovered URLs and crawl status
CREATE TABLE IF NOT EXISTS raw_reports (
  id INTEGER PRIMARY KEY,
  url TEXT UNIQUE NOT NULL,
  source TEXT NOT NULL,
  discovered_at TEXT NOT NULL,
  last_crawled_at TEXT,
  etag TEXT,
  change_hash TEXT,
  attempts INTEGER DEFAULT 0,
  status TEXT DEFAULT 'new'
);
CREATE INDEX IF NOT EXISTS idx_raw_source ON raw_reports(source);

-- parsed_reports: cleaned, normalised text
CREATE TABLE IF NOT EXISTS parsed_reports (
  id INTEGER PRIMARY KEY,
  raw_id INTEGER NOT NULL REFERENCES raw_reports(id) ON DELETE CASCADE,
  title TEXT,
  author TEXT,
  published_at TEXT,
  word_count INTEGER,
  content_hash TEXT,
  content TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_parsed_raw ON parsed_reports(raw_id);

-- summaries: model outputs + QC
CREATE TABLE IF NOT EXISTS summaries (
  id INTEGER PRIMARY KEY,
  parsed_id INTEGER NOT NULL REFERENCES parsed_reports(id) ON DELETE CASCADE,
  tldr TEXT,
  takeaways_json TEXT NOT NULL,
  key_quotes_json TEXT,
  tags_json TEXT,
  summary_hash TEXT,
  quality_score REAL DEFAULT 0,
  synced_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_summaries_parsed ON summaries(parsed_id);

-- reports: public shape for API / frontend
CREATE TABLE IF NOT EXISTS reports (
  id INTEGER PRIMARY KEY,
  summary_id INTEGER NOT NULL REFERENCES summaries(id) ON DELETE CASCADE,
  title TEXT,
  source TEXT,
  tldr TEXT,
  takeaways_json TEXT,
  key_quotes_json TEXT,
  tags_json TEXT,
  content_hash TEXT,
  created_at TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_reports_source ON reports(source);
`;

const POSTGRES_SCHEMA = `
-- raw_reports: discovered URLs and crawl status
CREATE TABLE IF NOT EXISTS raw_reports (
  id SERIAL PRIMARY KEY,
  url TEXT UNIQUE NOT NULL,
  source TEXT NOT NULL,
  discovered_at TIMESTAMP WITH TIME ZONE NOT NULL,
  last_crawled_at TIMESTAMP WITH TIME ZONE,
  etag TEXT,
  change_hash TEXT,
  attempts INTEGER DEFAULT 0,
  status TEXT DEFAULT 'new'
);
CREATE INDEX IF NOT EXISTS idx_raw_source ON raw_reports(source);

-- parsed_reports: cleaned, normalised text
CREATE TABLE IF NOT EXISTS parsed_reports (
  id SERIAL PRIMARY KEY,
  raw_id INTEGER NOT NULL REFERENCES raw_reports(id) ON DELETE CASCADE,
  title TEXT,
  author TEXT,
  published_at TIMESTAMP WITH TIME ZONE,
  word_count INTEGER,
  content_hash TEXT,
  content TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_parsed_raw ON parsed_reports(raw_id);

-- summaries: model outputs + QC
CREATE TABLE IF NOT EXISTS summaries (
  id SERIAL PRIMARY KEY,
  parsed_id INTEGER NOT NULL REFERENCES parsed_reports(id) ON DELETE CASCADE,
  tldr TEXT,
  takeaways_json JSONB NOT NULL,
  key_quotes_json JSONB,
  tags_json JSONB,
  summary_hash TEXT,
  quality_score REAL DEFAULT 0,
  synced_at TIMESTAMP WITH TIME ZONE
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_summaries_parsed ON summaries(parsed_id);

-- reports: public shape for API / frontend
CREATE TABLE IF NOT EXISTS reports (
  id SERIAL PRIMARY KEY,
  summary_id INTEGER NOT NULL REFERENCES summaries(id) ON DELETE CASCADE,
  title TEXT,
  source TEXT,
  tldr TEXT,
  takeaways_json JSONB,
  key_quotes_json JSONB,
  tags_json JSONB,
  content_hash TEXT,
  created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_reports_source ON reports(source);
`;

export async function createDatabaseConnection(config: DatabaseConfig): Promise<DatabaseConnection> {
  const { type, url, logger } = config;

  if (type === 'sqlite') {
    // Ensure data directory exists
    let dbPath = url.replace('file:', '');
    if (dbPath === ':memory:') {
      // Keep :memory: as is for in-memory database
    } else {
      const dbDir = path.dirname(dbPath);
      if (!fs.existsSync(dbDir)) {
        fs.mkdirSync(dbDir, { recursive: true });
      }
    }

    return new Promise<DatabaseConnection>((resolve, reject) => {
      const db = new sqlite3.Database(dbPath, (err) => {
        if (err) {
          logger?.error({ error: err }, 'Failed to connect to SQLite database');
          reject(err);
          return;
        }

        // Initialize schema
        db.exec(SQL_SCHEMA, (execErr) => {
          if (execErr) {
            logger?.error({ error: execErr }, 'Failed to initialize SQLite schema');
            reject(execErr);
            return;
          }

          const connection: DatabaseConnection = {
            type: 'sqlite',
            sqlite: db,
            
            async query(sql: string, params: unknown[] = []): Promise<unknown[]> {
              return new Promise((queryResolve, queryReject) => {
                db.all(sql, params, (err, rows) => {
                  if (err) {
                    logger?.error({ sql, params, error: err }, 'SQLite query failed');
                    queryReject(err);
                  } else {
                    queryResolve(rows || []);
                  }
                });
              });
            },

            async get(sql: string, params: unknown[] = []): Promise<unknown | null> {
              return new Promise((getResolve, getReject) => {
                db.get(sql, params, (err, row) => {
                  if (err) {
                    logger?.error({ sql, params, error: err }, 'SQLite get failed');
                    getReject(err);
                  } else {
                    getResolve(row || null);
                  }
                });
              });
            },

            async run(sql: string, params: unknown[] = []): Promise<{ changes: number; lastInsertRowid?: number }> {
              return new Promise((runResolve, runReject) => {
                db.run(sql, params, function(err) {
                  if (err) {
                    logger?.error({ sql, params, error: err }, 'SQLite run failed');
                    runReject(err);
                  } else {
                    const result: { changes: number; lastInsertRowid?: number } = {
                      changes: this.changes,
                    };
                    if (this.lastID) {
                      result.lastInsertRowid = this.lastID;
                    }
                    runResolve(result);
                  }
                });
              });
            },

            async close(): Promise<void> {
              return new Promise((closeResolve, closeReject) => {
                db.close((err) => {
                  if (err) {
                    logger?.error({ error: err }, 'Failed to close SQLite database');
                    closeReject(err);
                  } else {
                    closeResolve();
                  }
                });
              });
            },
          };

          resolve(connection);
        });
      });
    });
  } 
  
  if (type === 'postgres') {
    const pool = new Pool({ connectionString: url });

    // Initialize schema
    await pool.query(POSTGRES_SCHEMA);

    return {
      type: 'postgres',
      postgres: pool,
      
      async query(sql: string, params: unknown[] = []): Promise<unknown[]> {
        try {
          const result = await pool.query(sql, params);
          return result.rows;
        } catch (error) {
          logger?.error({ sql, params, error }, 'PostgreSQL query failed');
          throw error;
        }
      },

      async get(sql: string, params: unknown[] = []): Promise<unknown | null> {
        try {
          const result = await pool.query(sql, params);
          return result.rows[0] || null;
        } catch (error) {
          logger?.error({ sql, params, error }, 'PostgreSQL get failed');
          throw error;
        }
      },

      async run(sql: string, params: unknown[] = []): Promise<{ changes: number; lastInsertRowid?: number }> {
        try {
          const result = await pool.query(sql, params);
          const returnResult: { changes: number; lastInsertRowid?: number } = {
            changes: result.rowCount || 0,
          };
          if (result.rows[0]?.id) {
            returnResult.lastInsertRowid = result.rows[0].id as number;
          }
          return returnResult;
        } catch (error) {
          logger?.error({ sql, params, error }, 'PostgreSQL run failed');
          throw error;
        }
      },

      async close(): Promise<void> {
        await pool.end();
      },
    };
  }

  throw new Error(`Unsupported database type: ${type}`);
}

export async function testDatabaseConnection(connection: DatabaseConnection): Promise<boolean> {
  try {
    await connection.query('SELECT 1 as test');
    return true;
  } catch {
    return false;
  }
}
