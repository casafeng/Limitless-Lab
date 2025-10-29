import { createDatabaseConnection } from '../src/utils/database';
import { DatabaseReportRepository } from '../src/repositories/reportRepository';
import { IngestRequest } from '../src/schema/validators';
import { createLogger } from '../src/utils/logger';
import { config } from 'dotenv';
import crypto from 'crypto';

config();

const logger = createLogger({ level: 'info', pretty: true });

const SAMPLE_REPORTS: IngestRequest[] = [
  {
    title: "Digital Transformation in Consulting",
    source: "Bain" as const,
    tldr: "Consulting firms are pivoting to implementation-led engagements. 75% of projects now include technology deployment, marking a shift from advisory-only models to outcome-based partnerships.",
    takeaways: [
      "75% of consulting engagements now include technology implementation",
      "Outcome-based pricing models surged 40% in 2024",
      "Traditional PowerPoint delivery is being replaced by hands-on execution",
      "Client retention improved 60% with implementation partnerships"
    ],
    keyQuotes: [
      "The days of delivering a PowerPoint and walking away are over.",
      "Clients want partners, not just advisors.",
      "Implementation expertise is becoming the new competitive advantage."
    ],
    tags: ["Consulting", "Digital Transformation", "Technology", "Implementation"],
    contentHash: "a1b2c3d4e5f6",
  },
  {
    title: "GenAI Adoption in Professional Services 2025",
    source: "McKinsey" as const,
    tldr: "Generative AI is moving from experimentation to production across professional services. Early adopters report 30-50% productivity gains in research and content creation workflows.",
    takeaways: [
      "85% of consulting firms have active GenAI pilots in production",
      "Content creation workflows see 30-50% productivity improvements",
      "Client-facing AI tools becoming standard service offerings",
      "Investment in AI capabilities increased 200% year-over-year"
    ],
    keyQuotes: [
      "We're no longer asking if AI will transform consulting—we're optimizing how fast we can integrate it.",
      "The firms that scale AI effectively will dominate the next decade.",
      "Human expertise plus AI capabilities creates unprecedented client value."
    ],
    tags: ["Artificial Intelligence", "GenAI", "Productivity", "Professional Services"],
    contentHash: "b2c3d4e5f6a1",
  },
  {
    title: "The Rise of Boutique Strategy Firms",
    source: "BCG" as const,
    tldr: "Specialized boutique consulting firms are capturing market share from traditional Big 3 players by offering deep domain expertise and agile delivery models tailored to specific industries.",
    takeaways: [
      "Boutique firms grew 25% faster than traditional consultancies in 2024",
      "Specialized expertise commands 20-30% premium pricing",
      "Agile methodology adoption increased client satisfaction by 45%",
      "Partner-to-project ratios improved outcomes and reduced timeline by 35%"
    ],
    keyQuotes: [
      "Depth beats breadth in today's specialized business landscape.",
      "Clients prefer focused expertise over generalist approaches.",
      "The future of consulting is vertical, not horizontal."
    ],
    tags: ["Strategy", "Boutique Consulting", "Specialization", "Market Trends"],
    contentHash: "c3d4e5f6a1b2",
  }
];

function generateContentHash(content: string): string {
  return crypto.createHash('sha256').update(content).digest('hex').substring(0, 12);
}

async function seedDatabase(): Promise<void> {
  try {
    logger.info('Starting database seeding...');

    // Connect to database
    const db = await createDatabaseConnection({
      type: process.env.DATABASE_URL?.startsWith('postgres') ? 'postgres' : 'sqlite',
      url: process.env.DATABASE_URL || 'file:../data/reports.db',
      logger,
    });

    const repository = new DatabaseReportRepository(db, logger);

    // Check if data already exists
    const existingReports = await repository.list({ limit: 1, offset: 0 });
    if (existingReports.total > 0) {
      logger.info({ count: existingReports.total }, 'Database already contains reports, skipping seed');
      await db.close();
      return;
    }

    // Seed reports
    let createdCount = 0;
    let skippedCount = 0;

    for (const reportData of SAMPLE_REPORTS) {
      try {
        // Generate a deterministic but realistic content hash
        const contentForHash = `${reportData.title}${reportData.tldr}${reportData.takeaways.join('')}`;
        reportData.contentHash = generateContentHash(contentForHash);

        const existing = await repository.findByContentHash(reportData.contentHash);
        
        if (existing) {
          logger.info({ title: reportData.title }, 'Report already exists, skipping');
          skippedCount++;
          continue;
        }

        const created = await repository.create(reportData);
        logger.info({ 
          id: created.id, 
          title: created.title, 
          source: created.source 
        }, 'Report created');
        createdCount++;
      } catch (error) {
        logger.error({ title: reportData.title, error }, 'Failed to create report');
      }
    }

    await db.close();

    logger.info({ 
      created: createdCount, 
      skipped: skippedCount, 
      total: SAMPLE_REPORTS.length 
    }, 'Database seeding completed');

  } catch (error) {
    logger.error({ error }, 'Database seeding failed');
    throw error;
  }
}

// Run seeding if this file is executed directly
if (require.main === module) {
  seedDatabase()
    .then(() => {
      console.log('Seeding completed successfully');
      process.exit(0);
    })
    .catch((error) => {
      console.error('Seeding failed:', error);
      process.exit(1);
    });
}
