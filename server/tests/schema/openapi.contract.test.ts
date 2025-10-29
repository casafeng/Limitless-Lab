import {
  ReportSchema,
  IngestRequestSchema,
  ListReportsResponseSchema,
  HealthResponseSchema,
  IngestResponseSchema,
} from '../../src/schema/validators';

describe('OpenAPI Contract Tests', () => {
  describe('Report Schema', () => {
    it('should validate example report from OpenAPI spec', () => {
      const exampleReport = {
        id: 1,
        title: "Digital Transformation in Consulting",
        source: "Bain",
        tldr: "Consulting firms are pivoting to implementation-led engagements.",
        takeaways: [
          "75% of engagements now include technology implementation",
          "Outcome-based pricing surged 40% in 2024"
        ],
        keyQuotes: [
          "The days of delivering a PowerPoint and walking away are over."
        ],
        tags: ["Consulting", "Digital", "AI"],
        contentHash: "b9f2e8"
      };

      const result = ReportSchema.safeParse(exampleReport);
      expect(result.success).toBe(true);
      
      if (result.success) {
        expect(result.data).toEqual(exampleReport);
      }
    });

    it('should reject invalid report data', () => {
      const invalidReport = {
        id: "not-a-number", // Should be number
        title: "",          // Should not be empty
        source: "InvalidSource", // Should be enum value
        tldr: "Valid tldr",
        takeaways: [],      // Should not be empty
        keyQuotes: ["Valid quote"],
        tags: [],           // Should not be empty
        contentHash: "invalid-hash!" // Should be hexadecimal
      };

      const result = ReportSchema.safeParse(invalidReport);
      expect(result.success).toBe(false);
    });

    it('should handle optional keyQuotes field', () => {
      const reportWithoutQuotes = {
        id: 1,
        title: "Test Report",
        source: "McKinsey",
        tldr: "Test summary",
        takeaways: ["Key point"],
        tags: ["Test"],
        contentHash: "abc123"
      };

      const result = ReportSchema.safeParse(reportWithoutQuotes);
      expect(result.success).toBe(true);
      
      if (result.success) {
        expect(result.data.keyQuotes).toEqual([]);
      }
    });
  });

  describe('IngestRequest Schema', () => {
    it('should validate example ingest request from OpenAPI spec', () => {
      const exampleRequest = {
        title: "GenAI & Consulting 2025",
        source: "McKinsey",
        tldr: "GenAI moving to delivery stage.",
        takeaways: ["75% of engagements include tech implementation"],
        keyQuotes: ["Delivery over decks is the new paradigm"],
        tags: ["AI", "Consulting"],
        contentHash: "fdc201"
      };

      const result = IngestRequestSchema.safeParse(exampleRequest);
      expect(result.success).toBe(true);
      
      if (result.success) {
        expect(result.data).toEqual(exampleRequest);
      }
    });

    it('should validate all supported sources', () => {
      const sources = ["McKinsey", "BCG", "Bain", "Vogue Business"];
      
      sources.forEach(source => {
        const request = {
          title: "Test Report",
          source,
          tldr: "Test summary",
          takeaways: ["Key point"],
          keyQuotes: ["Quote"],
          tags: ["Test"],
          contentHash: "abc123"
        };

        const result = IngestRequestSchema.safeParse(request);
        expect(result.success).toBe(true);
      });
    });

    it('should enforce content hash format', () => {
      const validHashes = [
        "abc123",
        "1234567890abcdef",
        "a1b2c3d4e5f6",
        "deadbeef",
      ];

      const invalidHashes = [
        "ABC123",     // Uppercase not allowed
        "abc-123",    // Hyphens not allowed
        "abc123!",    // Special chars not allowed
        "abc",        // Too short
        "",           // Empty
        "g1h2",       // Invalid hex characters
      ];

      validHashes.forEach(hash => {
        const request = {
          title: "Test",
          source: "McKinsey",
          tldr: "Test",
          takeaways: ["Test"],
          tags: ["Test"],
          contentHash: hash
        };

        const result = IngestRequestSchema.safeParse(request);
        expect(result.success).toBe(true);
      });

      invalidHashes.forEach(hash => {
        const request = {
          title: "Test",
          source: "McKinsey",
          tldr: "Test",
          takeaways: ["Test"],
          tags: ["Test"],
          contentHash: hash
        };

        const result = IngestRequestSchema.safeParse(request);
        expect(result.success).toBe(false);
      });
    });
  });

  describe('ListReportsResponse Schema', () => {
    it('should validate example list response', () => {
      const exampleResponse = {
        total: 42,
        items: [
          {
            id: 1,
            title: "Digital Transformation in Consulting",
            source: "Bain",
            tldr: "Consulting firms are pivoting to implementation-led engagements.",
            takeaways: [
              "75% of engagements now include technology implementation",
              "Outcome-based pricing surged 40% in 2024"
            ],
            keyQuotes: [
              "The days of delivering a PowerPoint and walking away are over."
            ],
            tags: ["Consulting", "Digital", "AI"],
            contentHash: "b9f2e8"
          }
        ]
      };

      const result = ListReportsResponseSchema.safeParse(exampleResponse);
      expect(result.success).toBe(true);
      
      if (result.success) {
        expect(result.data.total).toBe(42);
        expect(result.data.items).toHaveLength(1);
      }
    });

    it('should handle empty results', () => {
      const emptyResponse = {
        total: 0,
        items: []
      };

      const result = ListReportsResponseSchema.safeParse(emptyResponse);
      expect(result.success).toBe(true);
    });
  });

  describe('HealthResponse Schema', () => {
    it('should validate health check response', () => {
      const healthResponse = {
        status: "ok",
        database: "connected",
        timestamp: new Date().toISOString()
      };

      const result = HealthResponseSchema.safeParse(healthResponse);
      expect(result.success).toBe(true);
      
      if (result.success) {
        expect(result.data.status).toBe("ok");
        expect(result.data.database).toBe("connected");
      }
    });
  });

  describe('IngestResponse Schema', () => {
    it('should validate created response', () => {
      const createdResponse = {
        id: 123,
        status: "created"
      };

      const result = IngestResponseSchema.safeParse(createdResponse);
      expect(result.success).toBe(true);
    });

    it('should validate deduplicated response', () => {
      const deduplicatedResponse = {
        id: 456,
        status: "deduplicated"
      };

      const result = IngestResponseSchema.safeParse(deduplicatedResponse);
      expect(result.success).toBe(true);
    });

    it('should reject invalid status', () => {
      const invalidResponse = {
        id: 123,
        status: "unknown"
      };

      const result = IngestResponseSchema.safeParse(invalidResponse);
      expect(result.success).toBe(false);
    });
  });
});
