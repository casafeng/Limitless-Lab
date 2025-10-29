import { ReportRepository } from '../repositories/reportRepository';
import { 
  Report, 
  IngestRequest, 
  ListReportsQuery, 
  IngestResponse, 
  ListReportsResponse 
} from '../schema/validators';
import { Logger } from 'pino';

export interface ReportService {
  listReports(query: ListReportsQuery): Promise<ListReportsResponse>;
  getReport(id: number): Promise<Report | null>;
  ingestReport(data: IngestRequest): Promise<IngestResponse>;
  searchReports(query: string, source?: string, limit?: number, offset?: number): Promise<ListReportsResponse>;
}

export class DatabaseReportService implements ReportService {
  constructor(
    private readonly repository: ReportRepository,
    private readonly logger?: Logger
  ) {}

  async listReports(query: ListReportsQuery): Promise<ListReportsResponse> {
    this.logger?.debug({ query }, 'Listing reports');
    
    try {
      const result = await this.repository.list(query);
      
      this.logger?.info({ 
        total: result.total, 
        returned: result.items.length,
        query 
      }, 'Reports listed successfully');
      
      return result;
    } catch (error) {
      this.logger?.error({ query, error }, 'Failed to list reports');
      throw new Error('Failed to retrieve reports');
    }
  }

  async getReport(id: number): Promise<Report | null> {
    this.logger?.debug({ id }, 'Getting report by ID');
    
    try {
      const report = await this.repository.findById(id);
      
      if (report) {
        this.logger?.info({ id, title: report.title }, 'Report retrieved successfully');
      } else {
        this.logger?.warn({ id }, 'Report not found');
      }
      
      return report;
    } catch (error) {
      this.logger?.error({ id, error }, 'Failed to get report');
      throw new Error('Failed to retrieve report');
    }
  }

  async ingestReport(data: IngestRequest): Promise<IngestResponse> {
    const { title, contentHash } = data;
    
    this.logger?.debug({ title, contentHash }, 'Ingesting report');
    
    try {
      // Check for existing report with same content hash (deduplication)
      const existingReport = await this.repository.findByContentHash(contentHash);
      
      if (existingReport) {
        this.logger?.info({ 
          id: existingReport.id, 
          title, 
          contentHash 
        }, 'Report deduplicated - already exists');
        
        return {
          id: existingReport.id,
          status: 'deduplicated',
        };
      }
      
      // Create new report
      const newReport = await this.repository.create(data);
      
      this.logger?.info({ 
        id: newReport.id, 
        title: newReport.title, 
        source: newReport.source,
        contentHash 
      }, 'Report created successfully');
      
      return {
        id: newReport.id,
        status: 'created',
      };
    } catch (error) {
      this.logger?.error({ title, contentHash, error }, 'Failed to ingest report');
      throw new Error('Failed to ingest report');
    }
  }

  async searchReports(
    query: string, 
    source?: string, 
    limit = 20, 
    offset = 0
  ): Promise<ListReportsResponse> {
    this.logger?.debug({ query, source, limit, offset }, 'Searching reports');
    
    try {
      const searchQuery: ListReportsQuery = {
        q: query,
        source: source as any, // Type assertion for enum
        limit,
        offset,
      };
      
      return await this.listReports(searchQuery);
    } catch (error) {
      this.logger?.error({ query, source, error }, 'Failed to search reports');
      throw new Error('Failed to search reports');
    }
  }
}

