import { DatabaseReportService } from '../../src/services/reportService';
import { ReportRepository } from '../../src/repositories/reportRepository';
import { mockIngestRequest, mockReport, createMockReport } from '../utils/fixtures';
import { ListReportsQuery, Report, IngestRequest } from '../../src/schema/validators';

// Mock repository
class MockReportRepository implements ReportRepository {
  private reports: Report[] = [];
  private nextId = 1;

  async list(query: ListReportsQuery): Promise<{ total: number; items: Report[] }> {
    let filteredReports = [...this.reports];
    
    // Apply source filter
    if (query.source) {
      filteredReports = filteredReports.filter(r => r.source === query.source);
    }
    
    // Apply search filter
    if (query.q) {
      const searchTerm = query.q.toLowerCase();
      filteredReports = filteredReports.filter(r => 
        r.title.toLowerCase().includes(searchTerm) ||
        r.tldr.toLowerCase().includes(searchTerm) ||
        r.tags.some(tag => tag.toLowerCase().includes(searchTerm))
      );
    }
    
    const total = filteredReports.length;
    const offset = query.offset || 0;
    const limit = query.limit || 20;
    
    const items = filteredReports.slice(offset, offset + limit);
    
    return { total, items };
  }

  async findById(id: number): Promise<Report | null> {
    return this.reports.find(r => r.id === id) || null;
  }

  async findByContentHash(contentHash: string): Promise<Report | null> {
    return this.reports.find(r => r.contentHash === contentHash) || null;
  }

  async create(data: IngestRequest): Promise<Report> {
    const report: Report = {
      id: this.nextId++,
      ...data,
    };
    this.reports.push(report);
    return report;
  }

  async search(searchQuery: string, source?: any, limit?: number, offset?: number): Promise<{ total: number; items: Report[] }> {
    return this.list({ q: searchQuery, source, limit: limit || 20, offset: offset || 0 });
  }

  // Test helpers
  clear(): void {
    this.reports = [];
    this.nextId = 1;
  }

  seed(reports: Report[]): void {
    this.reports = [...reports];
    this.nextId = reports.length > 0 ? Math.max(...reports.map(r => r.id)) + 1 : 1;
  }
}

describe('ReportService', () => {
  let service: DatabaseReportService;
  let repository: MockReportRepository;

  beforeEach(() => {
    repository = new MockReportRepository();
    service = new DatabaseReportService(repository);
  });

  describe('listReports', () => {
    beforeEach(() => {
      repository.seed([
        createMockReport({ 
          id: 1, 
          source: 'McKinsey' as any, 
          title: 'AI Report',
          tags: ['AI', 'Technology']
        }),
        createMockReport({ 
          id: 2, 
          source: 'BCG' as any, 
          title: 'Climate Report',
          tags: ['Climate', 'Environment']
        }),
        createMockReport({ 
          id: 3, 
          source: 'McKinsey' as any, 
          title: 'Digital Report',
          tags: ['Digital', 'Transformation']
        }),
      ]);
    });

    it('should return all reports when no filters applied', async () => {
      const result = await service.listReports({ limit: 10, offset: 0 });
      
      expect(result.total).toBe(3);
      expect(result.items).toHaveLength(3);
    });

    it('should filter by source', async () => {
      const result = await service.listReports({ 
        source: 'McKinsey', 
        limit: 10, 
        offset: 0 
      });
      
      expect(result.total).toBe(2);
      expect(result.items).toHaveLength(2);
      expect(result.items.every(r => r.source === 'McKinsey')).toBe(true);
    });

    it('should filter by search query', async () => {
      const result = await service.listReports({ 
        q: 'AI', 
        limit: 10, 
        offset: 0 
      });
      
      expect(result.total).toBe(1);
      expect(result.items[0]?.title).toBe('AI Report');
    });

    it('should apply pagination', async () => {
      const result = await service.listReports({ 
        limit: 2, 
        offset: 1 
      });
      
      expect(result.total).toBe(3);
      expect(result.items).toHaveLength(2);
    });
  });

  describe('getReport', () => {
    beforeEach(() => {
      repository.seed([mockReport]);
    });

    it('should return report when found', async () => {
      const result = await service.getReport(1);
      
      expect(result).toEqual(mockReport);
    });

    it('should return null when not found', async () => {
      const result = await service.getReport(999);
      
      expect(result).toBeNull();
    });
  });

  describe('ingestReport', () => {
    it('should create new report when content hash is unique', async () => {
      const result = await service.ingestReport(mockIngestRequest);
      
      expect(result.status).toBe('created');
      expect(result.id).toBe(1);
      
      const created = await repository.findById(1);
      expect(created?.title).toBe(mockIngestRequest.title);
    });

    it('should deduplicate when content hash already exists', async () => {
      // First ingestion
      await service.ingestReport(mockIngestRequest);
      
      // Second ingestion with same content hash
      const result = await service.ingestReport(mockIngestRequest);
      
      expect(result.status).toBe('deduplicated');
      expect(result.id).toBe(1); // Same ID as first report
      
      // Should still only have one report
      const allReports = await repository.list({ limit: 100, offset: 0 });
      expect(allReports.total).toBe(1);
    });

    it('should create separate reports for different content hashes', async () => {
      await service.ingestReport(mockIngestRequest);
      
      const differentRequest = {
        ...mockIngestRequest,
        contentHash: 'different-hash',
        title: 'Different Report',
      };
      
      const result = await service.ingestReport(differentRequest);
      
      expect(result.status).toBe('created');
      expect(result.id).toBe(2);
      
      const allReports = await repository.list({ limit: 100, offset: 0 });
      expect(allReports.total).toBe(2);
    });
  });

  describe('searchReports', () => {
    beforeEach(() => {
      repository.seed([
        createMockReport({ 
          id: 1, 
          source: 'McKinsey' as any, 
          title: 'AI in Healthcare',
          tags: ['AI', 'Healthcare']
        }),
        createMockReport({ 
          id: 2, 
          source: 'BCG' as any, 
          title: 'Digital Transformation',
          tags: ['Digital', 'Transformation']
        }),
      ]);
    });

    it('should search across title and tags', async () => {
      const result = await service.searchReports('AI');
      
      expect(result.total).toBe(1);
      expect(result.items[0]?.title).toBe('AI in Healthcare');
    });

    it('should combine search with source filter', async () => {
      const result = await service.searchReports('Digital', 'BCG');
      
      expect(result.total).toBe(1);
      expect(result.items[0]?.source).toBe('BCG');
    });

    it('should return empty results when no matches', async () => {
      const result = await service.searchReports('NonexistentTerm');
      
      expect(result.total).toBe(0);
      expect(result.items).toHaveLength(0);
    });
  });
});
