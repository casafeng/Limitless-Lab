import { z } from 'zod';

// Base schemas
export const SourceSchema = z.enum(['McKinsey', 'BCG', 'Bain', 'Vogue Business']);

export const ContentHashSchema = z
  .string()
  .regex(/^[a-f0-9]+$/, 'Content hash must be hexadecimal')
  .min(6)
  .max(64);

// Report schemas
export const ReportSchema = z.object({
  id: z.number().int().positive(),
  title: z.string().min(1).max(500),
  source: SourceSchema,
  tldr: z.string().min(1).max(1000),
  takeaways: z.array(z.string().min(1)).min(1),
  keyQuotes: z.array(z.string().min(1)).default([]),
  tags: z.array(z.string().min(1)).min(1),
  contentHash: ContentHashSchema,
});

export const IngestRequestSchema = z.object({
  title: z.string().min(1).max(500),
  source: SourceSchema,
  tldr: z.string().min(1).max(1000),
  takeaways: z.array(z.string().min(1)).min(1),
  keyQuotes: z.array(z.string().min(1)).default([]),
  tags: z.array(z.string().min(1)).min(1),
  contentHash: ContentHashSchema,
});

// Query parameter schemas
export const ListReportsQuerySchema = z.object({
  source: SourceSchema.optional(),
  q: z.string().optional(),
  limit: z
    .string()
    .optional()
    .transform((val) => (val ? parseInt(val, 10) : 20))
    .refine((val) => val >= 1 && val <= 100, {
      message: 'Limit must be between 1 and 100',
    }),
  offset: z
    .string()
    .optional()
    .transform((val) => (val ? parseInt(val, 10) : 0))
    .refine((val) => val >= 0, {
      message: 'Offset must be non-negative',
    }),
});

export const GetReportParamsSchema = z.object({
  id: z
    .string()
    .transform((val) => parseInt(val, 10))
    .refine((val) => val > 0, {
      message: 'ID must be a positive integer',
    }),
});

// Response schemas
export const ListReportsResponseSchema = z.object({
  total: z.number().int().nonnegative(),
  items: z.array(ReportSchema),
});

export const IngestResponseSchema = z.object({
  id: z.number().int().positive(),
  status: z.enum(['created', 'deduplicated']),
});

export const HealthResponseSchema = z.object({
  status: z.literal('ok'),
  database: z.literal('connected'),
  timestamp: z.string().datetime(),
});

export const ErrorResponseSchema = z.object({
  error: z.string(),
  details: z.array(z.string()).optional(),
});

// Type exports
export type Report = z.infer<typeof ReportSchema>;
export type IngestRequest = z.infer<typeof IngestRequestSchema>;
export type ListReportsQuery = z.infer<typeof ListReportsQuerySchema>;
export type GetReportParams = z.infer<typeof GetReportParamsSchema>;
export type ListReportsResponse = z.infer<typeof ListReportsResponseSchema>;
export type IngestResponse = z.infer<typeof IngestResponseSchema>;
export type HealthResponse = z.infer<typeof HealthResponseSchema>;
export type ErrorResponse = z.infer<typeof ErrorResponseSchema>;
export type Source = z.infer<typeof SourceSchema>;

