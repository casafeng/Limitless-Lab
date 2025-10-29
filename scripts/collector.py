"""
URL collector for ReportLab pipeline.
Discovers new reports from consulting firm websites.
"""

import asyncio
import aiohttp
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from typing import List, Dict, Set, Optional
from urllib.parse import urljoin, urlparse
from bs4 import BeautifulSoup
from tenacity import retry, stop_after_attempt, wait_exponential
import re

from config import config, setup_logging
from db_utils import raw_reports, RawReport, compute_change_hash, now_iso

logger = setup_logging('collector')

# Article URL patterns - only collect URLs that match these patterns
ARTICLE_PATTERNS = {
    "mckinsey.com": [
        r"/featured-insights/[^/?#]+/?$",
        r"/our-insights/[^/?#]+/?$", 
        r"/insights/[^/?#]+/?$"
    ],
    "bcg.com": [
        r"/publications/[^/?#]+/?$",
        r"/perspectives/[^/?#]+/?$",
        r"/insights/[^/?#]+/?$"
    ],
    "bain.com": [
        r"/insights/[^/?#]+/?$"
    ],
    "voguebusiness.com": [
        r"/(companies|technology|sustainability|fashion)/[^/?#]+/?$",
        r"/story/[^/?#]+/?$"
    ]
}

# Blocked URL patterns - never collect these
BLOCKED_PATTERNS = [
    r"/(topics|categories|industry|industries|tags|about|contact|careers)/",
    r"/page/\d+/?$",
    r"/(search|filter|sort)/",
    r"/\d{4}/\d{2}/?$",  # Date archive pages
    r"/(pdf|download)/",
    r"/#",  # Fragment-only URLs
    r"/insights/?$",  # Main insights landing page
    r"/featured-insights/?$",  # Main featured page
]

# Sitemap and RSS patterns to try for each source
DISCOVERY_URLS = {
    "mckinsey.com": [
        "/sitemap.xml",
        "/sitemap_index.xml", 
        "/insights/feed",
        "/feed"
    ],
    "bcg.com": [
        "/sitemap.xml",
        "/publications/sitemap.xml",
        "/feed.xml",
        "/rss"
    ],
    "bain.com": [
        "/sitemap.xml",
        "/insights/sitemap.xml",
        "/feed",
        "/rss.xml"
    ],
    "voguebusiness.com": [
        "/sitemap.xml",
        "/feed",
        "/rss"
    ]
}

class URLCollector:
    """Collects URLs from consulting firm websites."""
    
    def __init__(self):
        self.session: Optional[aiohttp.ClientSession] = None
        self.collected_urls: Set[str] = set()
        self.stats = {
            'urls_discovered': 0,
            'urls_enqueued': 0, 
            'urls_article_like': 0,
            'urls_blocked': 0,
            'sitemaps_found': 0,
            'rss_feeds_found': 0
        }
        
    async def __aenter__(self):
        """Async context manager entry."""
        # Rotate user agents to avoid detection
        user_agents = [
            'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        ]
        
        import random
        headers = {
            'User-Agent': random.choice(user_agents),
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.9',
            'Accept-Encoding': 'gzip, deflate, br',
            'Connection': 'keep-alive',
            'Upgrade-Insecure-Requests': '1',
            'Sec-Fetch-Dest': 'document',
            'Sec-Fetch-Mode': 'navigate',
        }
        
        timeout = aiohttp.ClientTimeout(total=config.scraping.request_timeout)
        self.session = aiohttp.ClientSession(
            headers=headers,
            timeout=timeout,
            connector=aiohttp.TCPConnector(limit=2)  # Lower concurrency
        )
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Async context manager exit."""
        if self.session:
            await self.session.close()
    
    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=10)
    )
    async def fetch_page(self, url: str) -> Optional[str]:
        """Fetch webpage content with retries."""
        try:
            logger.debug(f"Fetching {url}")
            
            async with self.session.get(url) as response:
                if response.status == 200:
                    content = await response.text()
                    logger.debug(f"Successfully fetched {url} ({len(content)} chars)")
                    return content
                else:
                    logger.warning(f"HTTP {response.status} for {url}")
                    return None
                    
        except aiohttp.ClientError as e:
            logger.error(f"Request error for {url}: {e}")
            raise
        except Exception as e:
            logger.error(f"Unexpected error fetching {url}: {e}")
            raise
    
    def is_article_url(self, url: str) -> bool:
        """Check if URL matches article patterns and isn't blocked."""
        parsed = urlparse(url)
        netloc = parsed.netloc.lower()
        path = parsed.path
        
        self.stats['urls_discovered'] += 1
        
        # Remove www. prefix for matching
        netloc_clean = netloc.replace('www.', '')
        
        # Check blocked patterns first
        for blocked_pattern in BLOCKED_PATTERNS:
            if re.search(blocked_pattern, path):
                self.stats['urls_blocked'] += 1
                logger.debug(f"Blocked URL (pattern match): {url}")
                return False
        
        # Check allowed patterns
        allowed_patterns = ARTICLE_PATTERNS.get(netloc_clean, [])
        if not allowed_patterns:
            logger.debug(f"No patterns for domain: {netloc_clean}")
            return False
        
        for pattern in allowed_patterns:
            if re.search(pattern, path):
                self.stats['urls_article_like'] += 1
                logger.debug(f"Article URL matched: {url}")
                return True
        
        logger.debug(f"URL doesn't match article patterns: {url}")
        return False
    
    async def parse_sitemap(self, sitemap_url: str) -> List[str]:
        """Parse XML sitemap and extract article URLs."""
        try:
            content = await self.fetch_page(sitemap_url)
            if not content:
                return []
            
            logger.debug(f"Parsing sitemap: {sitemap_url}")
            
            # Parse XML
            try:
                root = ET.fromstring(content)
            except ET.ParseError as e:
                logger.warning(f"Invalid XML in sitemap {sitemap_url}: {e}")
                return []
            
            urls = []
            
            # Handle sitemap index (contains links to other sitemaps)
            if 'sitemapindex' in root.tag.lower():
                for sitemap in root:
                    for child in sitemap:
                        if 'loc' in child.tag.lower():
                            sub_sitemap_url = child.text
                            if sub_sitemap_url:
                                # Recursively parse sub-sitemaps (limit depth)
                                sub_urls = await self.parse_sitemap(sub_sitemap_url)
                                urls.extend(sub_urls[:50])  # Limit per sub-sitemap
                                
            # Handle regular sitemap (contains URLs)
            else:
                for url_element in root:
                    url_text = None
                    last_mod = None
                    
                    for child in url_element:
                        if 'loc' in child.tag.lower():
                            url_text = child.text
                        elif 'lastmod' in child.tag.lower():
                            last_mod = child.text
                    
                    if url_text and self.is_article_url(url_text):
                        # Filter by date if available (last 12 months)
                        if last_mod:
                            try:
                                mod_date = datetime.fromisoformat(last_mod.replace('Z', '+00:00'))
                                cutoff = datetime.now() - timedelta(days=365)
                                if mod_date < cutoff.replace(tzinfo=mod_date.tzinfo):
                                    continue
                            except:
                                pass  # Include if we can't parse date
                        
                        urls.append(url_text)
            
            self.stats['sitemaps_found'] += 1
            logger.info(f"Found {len(urls)} URLs in sitemap: {sitemap_url}")
            return urls[:100]  # Limit total URLs per sitemap
            
        except Exception as e:
            logger.warning(f"Failed to parse sitemap {sitemap_url}: {e}")
            return []
    
    async def parse_rss_feed(self, feed_url: str) -> List[str]:
        """Parse RSS/Atom feed and extract article URLs."""
        try:
            content = await self.fetch_page(feed_url)
            if not content:
                return []
            
            logger.debug(f"Parsing RSS feed: {feed_url}")
            soup = BeautifulSoup(content, 'xml')
            
            urls = []
            
            # Try RSS format
            items = soup.find_all('item')
            if not items:
                # Try Atom format
                items = soup.find_all('entry')
            
            for item in items[:50]:  # Limit items per feed
                link = None
                pub_date = None
                
                # Extract link
                link_elem = item.find('link')
                if link_elem:
                    link = link_elem.get('href') or link_elem.get_text(strip=True)
                
                # Extract publication date
                pub_elem = item.find('pubDate') or item.find('published')
                if pub_elem:
                    pub_date = pub_elem.get_text(strip=True)
                
                if link and self.is_article_url(link):
                    # Filter by date (last 12 months)
                    if pub_date:
                        try:
                            from dateutil import parser as date_parser
                            parsed_date = date_parser.parse(pub_date)
                            cutoff = datetime.now() - timedelta(days=365)
                            if parsed_date < cutoff.replace(tzinfo=parsed_date.tzinfo):
                                continue
                        except:
                            pass  # Include if we can't parse date
                    
                    urls.append(link)
            
            self.stats['rss_feeds_found'] += 1
            logger.info(f"Found {len(urls)} URLs in RSS feed: {feed_url}")
            return urls
            
        except Exception as e:
            logger.warning(f"Failed to parse RSS feed {feed_url}: {e}")
            return []
    
    def extract_urls_from_html(self, content: str, base_url: str) -> List[str]:
        """Extract article URLs from HTML content using generic selectors."""
        soup = BeautifulSoup(content, 'html.parser')
        urls = []
        
        # Generic selectors for article links
        selectors = [
            'a[href*="/insights/"]',
            'a[href*="/featured-insights/"]', 
            'a[href*="/our-insights/"]',
            'a[href*="/publications/"]',
            'a[href*="/perspectives/"]',
            'a[href*="/story/"]',
            'a[href*="/article/"]',
            'a[href*="/companies/"]',
            'a[href*="/technology/"]',
            'a[href*="/sustainability/"]',
            '.insight-item a',
            '.article-item a',
            '.story-item a',
            '.publication-item a'
        ]
        
        for selector in selectors:
            links = soup.select(selector)
            for link in links:
                href = link.get('href')
                if href:
                    full_url = urljoin(base_url, href)
                    if self.is_article_url(full_url):
                        urls.append(full_url)
        
        return list(set(urls))  # Remove duplicates
    
    async def collect_source_urls(self, source_name: str) -> List[str]:
        """Collect URLs from a specific source using sitemap/RSS first, then HTML fallback."""
        source_config = config.scraping.sources.get(source_name)
        if not source_config:
            logger.error(f"No configuration found for source: {source_name}")
            return []
        
        logger.info(f"Collecting URLs from {source_name}")
        base_url = source_config['base_url']
        netloc = urlparse(base_url).netloc.replace('www.', '')
        
        all_urls = []
        
        # 1. Try sitemaps and RSS feeds first (cleaner approach)
        discovery_urls = DISCOVERY_URLS.get(netloc, [])
        for discovery_path in discovery_urls:
            discovery_url = urljoin(base_url, discovery_path)
            
            try:
                if 'sitemap' in discovery_path:
                    logger.info(f"Trying sitemap: {discovery_url}")
                    sitemap_urls = await self.parse_sitemap(discovery_url)
                    all_urls.extend(sitemap_urls)
                    
                    if sitemap_urls:
                        logger.info(f"Successfully collected {len(sitemap_urls)} URLs from sitemap")
                        break  # Found working sitemap, skip others
                        
                elif any(feed_keyword in discovery_path for feed_keyword in ['feed', 'rss']):
                    logger.info(f"Trying RSS feed: {discovery_url}")
                    rss_urls = await self.parse_rss_feed(discovery_url)
                    all_urls.extend(rss_urls)
                    
                    if rss_urls:
                        logger.info(f"Successfully collected {len(rss_urls)} URLs from RSS feed")
                        
            except Exception as e:
                logger.debug(f"Failed to parse {discovery_url}: {e}")
                continue
            
            # Rate limiting between requests
            await asyncio.sleep(config.scraping.rate_limit_delay)
        
        # 2. Fallback to HTML scraping if we didn't find enough URLs
        if len(all_urls) < 10:
            logger.info(f"Sitemap/RSS yielded {len(all_urls)} URLs, trying HTML fallback")
            
            try:
                insights_url = source_config['insights_url']
                content = await self.fetch_page(insights_url)
                
                if content:
                    html_urls = self.extract_urls_from_html(content, base_url)
                    all_urls.extend(html_urls)
                    logger.info(f"HTML fallback found {len(html_urls)} additional URLs")
                else:
                    logger.warning(f"Failed to fetch HTML from {insights_url}")
                    
            except Exception as e:
                logger.warning(f"HTML fallback failed for {source_name}: {e}")
        
        # Remove duplicates and limit results
        unique_urls = list(dict.fromkeys(all_urls))  # Preserve order
        limited_urls = unique_urls[:50]  # Limit per source
        
        # Update stats
        self.stats['urls_enqueued'] += len(limited_urls)
        
        logger.info(f"Collected {len(limited_urls)} URLs from {source_name} "
                   f"(discovered: {self.stats['urls_discovered']}, "
                   f"article-like: {self.stats['urls_article_like']}, "
                   f"blocked: {self.stats['urls_blocked']})")
        
        # Rate limiting
        await asyncio.sleep(config.scraping.rate_limit_delay * 2)
        
        return limited_urls
    
    async def collect_all_sources(self) -> Dict[str, List[str]]:
        """Collect URLs from all configured sources."""
        results = {}
        
        for source_name in config.scraping.sources.keys():
            try:
                # Reset per-source stats
                source_stats = self.stats.copy()
                
                urls = await self.collect_source_urls(source_name)
                results[source_name] = urls
                self.collected_urls.update(urls)
                
                # Log per-source results
                logger.info(f"Source {source_name} results: {len(urls)} URLs collected, "
                           f"{self.stats['urls_article_like'] - source_stats['urls_article_like']} article-like, "
                           f"{self.stats['urls_blocked'] - source_stats['urls_blocked']} blocked")
                
                # Rate limiting between sources
                await asyncio.sleep(config.scraping.rate_limit_delay * 3)
                
            except Exception as e:
                logger.error(f"Failed to collect URLs from {source_name}: {e}")
                results[source_name] = []
        
        return results

class URLStorage:
    """Handles storing discovered URLs in the database."""
    
    def __init__(self):
        self.new_urls = 0
        self.updated_urls = 0
        self.duplicate_urls = 0
        self.stats = {
            'urls_stored': 0,
            'urls_rejected_duplicate': 0,
            'urls_rejected_invalid': 0
        }
    
    def store_urls(self, source_name: str, urls: List[str]) -> Dict[str, int]:
        """Store URLs in database with deduplication."""
        logger.info(f"Storing {len(urls)} URLs from {source_name}")
        
        stats = {'new': 0, 'updated': 0, 'duplicates': 0}
        
        for url in urls:
            try:
                # Check if URL already exists
                existing = raw_reports.find_by_url(url)
                
                if existing:
                    # URL exists, check if we should update it
                    if existing.status in ['failed', 'error']:
                        # Reset failed URLs for retry
                        raw_reports.update_crawl_status(
                            existing.id, 
                            'new', 
                            attempts=0
                        )
                        stats['updated'] += 1
                        logger.debug(f"Reset failed URL for retry: {url}")
                    else:
                        stats['duplicates'] += 1
                else:
                    # Create new raw report entry
                    raw_report = RawReport(
                        url=url,
                        source=source_name,
                        discovered_at=now_iso(),
                        status='new'
                    )
                    
                    raw_reports.create(raw_report)
                    stats['new'] += 1
                    logger.debug(f"Added new URL: {url}")
                    
            except Exception as e:
                logger.error(f"Failed to store URL {url}: {e}")
        
        logger.info(f"URL storage stats for {source_name}: {stats}")
        return stats

async def collect_urls(sources: Optional[List[str]] = None) -> Dict[str, Dict[str, int]]:
    """Main URL collection function with improved article detection."""
    if sources is None:
        sources = list(config.scraping.sources.keys())
    
    logger.info(f"Starting smart URL collection for sources: {sources}")
    
    results = {}
    storage = URLStorage()
    
    async with URLCollector() as collector:
        # Collect URLs from specified sources
        collected_urls = {}
        for source in sources:
            try:
                urls = await collector.collect_source_urls(source)
                collected_urls[source] = urls
            except Exception as e:
                logger.error(f"Failed to collect from {source}: {e}")
                collected_urls[source] = []
        
        # Store URLs in database
        for source, urls in collected_urls.items():
            try:
                stats = storage.store_urls(source, urls)
                results[source] = stats
            except Exception as e:
                logger.error(f"Failed to store URLs for {source}: {e}")
                results[source] = {'new': 0, 'updated': 0, 'duplicates': 0, 'errors': 1}
        
        # Log comprehensive summary
        total_new = sum(r.get('new', 0) for r in results.values())
        total_updated = sum(r.get('updated', 0) for r in results.values())
        total_duplicates = sum(r.get('duplicates', 0) for r in results.values())
        
        logger.info(f"Collection Summary:")
        logger.info(f"  URLs discovered: {collector.stats['urls_discovered']}")
        logger.info(f"  URLs article-like: {collector.stats['urls_article_like']}")
        logger.info(f"  URLs blocked: {collector.stats['urls_blocked']}")
        logger.info(f"  URLs enqueued: {collector.stats['urls_enqueued']}")
        logger.info(f"  Sitemaps found: {collector.stats['sitemaps_found']}")
        logger.info(f"  RSS feeds found: {collector.stats['rss_feeds_found']}")
        logger.info(f"  Final result: {total_new} new, {total_updated} updated, {total_duplicates} duplicates")
        
        # Add collector stats to results
        for source in results:
            results[source].update({
                'urls_discovered': collector.stats['urls_discovered'],
                'urls_article_like': collector.stats['urls_article_like'],
                'urls_blocked': collector.stats['urls_blocked']
            })
    
    return results

async def main():
    """CLI interface for URL collection."""
    import sys
    
    sources = None
    if len(sys.argv) > 1:
        sources = sys.argv[1].split(',')
        logger.info(f"Collecting from specified sources: {sources}")
    else:
        logger.info("Collecting from all configured sources")
    
    try:
        results = await collect_urls(sources)
        
        print("\nCollection Results:")
        print("-" * 50)
        for source, stats in results.items():
            print(f"{source:15} | New: {stats.get('new', 0):3} | "
                  f"Updated: {stats.get('updated', 0):3} | "
                  f"Duplicates: {stats.get('duplicates', 0):3}")
        
        return 0
        
    except Exception as e:
        logger.error(f"Collection failed: {e}")
        return 1

if __name__ == '__main__':
    exit_code = asyncio.run(main())
