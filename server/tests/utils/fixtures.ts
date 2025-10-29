import { IngestRequest, Report, Source } from '../../src/schema/validators';

export const mockIngestRequest: IngestRequest = {
  title: 'Test Report: Digital Innovation',
  source: 'McKinsey' as Source,
  tldr: 'A comprehensive analysis of digital innovation trends in consulting.',
  takeaways: [
    'Digital transformation accelerating across industries',
    'AI adoption increasing at 40% year-over-year',
    'Implementation expertise becoming critical differentiator'
  ],
  keyQuotes: [
    'The future belongs to firms that can execute, not just advise.',
    'Digital capabilities are now table stakes for competitive consulting.'
  ],
  tags: ['Digital', 'Innovation', 'Consulting', 'AI'],
  contentHash: 'abc123def456',
};

export const mockReport: Report = {
  id: 1,
  ...mockIngestRequest,
};

export const mockIngestRequestBCG: IngestRequest = {
  title: 'BCG Study: Climate Tech Investment Trends',
  source: 'BCG' as Source,
  tldr: 'Climate technology investments reached record highs in 2024, with renewable energy leading the way.',
  takeaways: [
    'Climate tech funding increased 65% in 2024',
    'Renewable energy projects dominate investment pipeline',
    'Carbon capture technologies gaining momentum'
  ],
  keyQuotes: [
    'We are witnessing the largest energy transition in human history.',
    'Climate tech is moving from niche to mainstream investment thesis.'
  ],
  tags: ['Climate', 'Technology', 'Investment', 'Energy'],
  contentHash: 'def456ghi789',
};

export const mockReportBCG: Report = {
  id: 2,
  ...mockIngestRequestBCG,
};

export function createMockIngestRequest(overrides: Partial<IngestRequest> = {}): IngestRequest {
  return {
    ...mockIngestRequest,
    ...overrides,
    contentHash: overrides.contentHash || `mock-${Date.now()}`, // Ensure unique hash
  };
}

export function createMockReport(overrides: Partial<Report> = {}): Report {
  return {
    ...mockReport,
    ...overrides,
    contentHash: overrides.contentHash || `mock-${Date.now()}`, // Ensure unique hash
  };
}
