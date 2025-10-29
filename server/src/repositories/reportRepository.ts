import { DatabaseConnection } from '../utils/database';
import { Report, IngestRequest, ListReportsQuery, Source } from '../schema/validators';
import { Logger } from 'pino';

export interface ReportRepository {
  list(query: ListReportsQuery): Promise<{ total: number; items: Report[] }>;
  findById(id: number): Promise<Report | null>;
  findByContentHash(contentHash: string): Promise<Report | null>;
  create(data: IngestRequest): Promise<Report>;
  search(searchQuery: string, source?: Source, limit?: number, offset?: number): Promise<{ total: number; items: Report[] }>;
}

interface ReportRow {
  id: number;
  title: string;
  source: string;
  tldr: string;
  takeaways_json: string;
  key_quotes_json: string | null;
  tags_json: string;
  content_hash: string;
  created_at: string;
}

export class DatabaseReportRepository implements ReportRepository {
  constructor(
    private readonly db: DatabaseConnection,
    private readonly logger?: Logger
  ) {}

  private mapRowToReport(row: ReportRow): Report {
    return {
      id: row.id,
      title: row.title,
      source: row.source as Source,
      tldr: row.tldr,
      takeaways: JSON.parse(row.takeaways_json) as string[],
      keyQuotes: row.key_quotes_json ? JSON.parse(row.key_quotes_json) as string[] : [],
      tags: JSON.parse(row.tags_json) as string[],
      contentHash: row.content_hash,
    };
  }

  async list(query: ListReportsQuery): Promise<{ total: number; items: Report[] }> {
    const { source, q, limit, offset } = query;
    
    let whereClause = '';
    let params: unknown[] = [];
    let paramIndex = 1;

    // Build WHERE clause
    const conditions: string[] = [];
    
    if (source) {
      conditions.push(`source = $${paramIndex++}`);
      params.push(source);
    }
    
    if (q) {
      const searchTerm = `%${q}%`;
      conditions.push(`(title LIKE $${paramIndex++} OR tldr LIKE $${paramIndex++} OR tags_json LIKE $${paramIndex++})`);
      params.push(searchTerm, searchTerm, searchTerm);
    }
    
    if (conditions.length > 0) {
      whereClause = `WHERE ${conditions.join(' AND ')}`;
    }

    // Get total count
    const countSql = `SELECT COUNT(*) as total FROM reports ${whereClause}`;
    const countResult = await this.db.get(countSql, params) as { total: number };
    const total = countResult.total;

    // Get paginated results
    const sql = `
      SELECT id, title, source, tldr, takeaways_json, key_quotes_json, tags_json, content_hash, created_at
      FROM reports 
      ${whereClause}
      ORDER BY created_at DESC 
      LIMIT $${paramIndex++} OFFSET $${paramIndex++}
    `;
    
    params.push(limit, offset);
    
    this.logger?.debug({ sql, params }, 'Executing list query');
    
    const rows = await this.db.query(sql, params) as ReportRow[];
    const items = rows.map(row => this.mapRowToReport(row));

    return { total, items };
  }

  async findById(id: number): Promise<Report | null> {
    const sql = `
      SELECT id, title, source, tldr, takeaways_json, key_quotes_json, tags_json, content_hash, created_at
      FROM reports 
      WHERE id = $1
    `;
    
    this.logger?.debug({ sql, params: [id] }, 'Executing findById query');
    
    const row = await this.db.get(sql, [id]) as ReportRow | null;
    
    if (!row) {
      return null;
    }
    
    return this.mapRowToReport(row);
  }

  async findByContentHash(contentHash: string): Promise<Report | null> {
    const sql = `
      SELECT id, title, source, tldr, takeaways_json, key_quotes_json, tags_json, content_hash, created_at
      FROM reports 
      WHERE content_hash = $1
    `;
    
    this.logger?.debug({ sql, params: [contentHash] }, 'Executing findByContentHash query');
    
    const row = await this.db.get(sql, [contentHash]) as ReportRow | null;
    
    if (!row) {
      return null;
    }
    
    return this.mapRowToReport(row);
  }

  async create(data: IngestRequest): Promise<Report> {
    const { title, source, tldr, takeaways, keyQuotes, tags, contentHash } = data;
    
    // For simplified implementation, we'll insert directly into reports table
    // In a full pipeline, this would go through raw_reports -> parsed_reports -> summaries -> reports
    const sql = `
      INSERT INTO reports (title, source, tldr, takeaways_json, key_quotes_json, tags_json, content_hash, summary_id, created_at)
      VALUES ($1, $2, $3, $4, $5, $6, $7, 0, datetime('now'))
      RETURNING id
    `;
    
    const params = [
      title,
      source,
      tldr,
      JSON.stringify(takeaways),
      JSON.stringify(keyQuotes),
      JSON.stringify(tags),
      contentHash,
    ];
    
    this.logger?.debug({ sql, params }, 'Executing create query');
    
    const result = await this.db.run(sql, params);
    const insertedId = result.lastInsertRowid;
    
    if (!insertedId) {
      throw new Error('Failed to create report: no ID returned');
    }
    
    // Fetch and return the created report
    const createdReport = await this.findById(insertedId);
    if (!createdReport) {
      throw new Error('Failed to retrieve created report');
    }
    
    return createdReport;
  }

  async search(
    searchQuery: string, 
    source?: Source, 
    limit = 20, 
    offset = 0
  ): Promise<{ total: number; items: Report[] }> {
    return this.list({ 
      q: searchQuery, 
      source, 
      limit, 
      offset 
    });
  }
}

