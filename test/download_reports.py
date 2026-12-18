#!/usr/bin/env python3
"""
Script to download company reports from Bundesanzeiger for major German companies.
Includes parallel processing, error handling, rate limiting, and progress tracking.
"""

import json
import logging
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Tuple
from concurrent.futures import ThreadPoolExecutor, as_completed
from tqdm import tqdm
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from bs4 import BeautifulSoup
import traceback
from ratelimit import limits, sleep_and_retry

from deutschland.bundesanzeiger import Bundesanzeiger
from deutschland.bundesanzeiger.logging_config import setup_logging

# List of major German companies to fetch reports for
COMPANIES = [
    "Deutsche Bahn AG",
    "BMW AG",
    "Volkswagen AG",
    "Siemens AG",
    "Deutsche Telekom AG"
]

# Constants for configuration
MAX_WORKERS = 4  # number of parallel downloads
PAGE_SIZE = 20  # reports per page
MAX_PAGES = None  # maximum pages to fetch per company (None for all)
REPORT_TYPES = [  # None for all types
    "Jahresabschluss",
    "Konzernabschluss",
    "Gesellschaftsbekanntmachungen"
]

# Directory structure configuration
BASE_REPORTS_DIR = Path("reports")
DEBUG_DIR = BASE_REPORTS_DIR / "debug"
LOGS_DIR = DEBUG_DIR / "logs"

# Rate limiting configuration
CALLS_PER_MINUTE = 30
ONE_MINUTE = 60

# Retry configuration
MAX_RETRIES = 5
RETRY_BACKOFF = 1
RETRY_STATUS_CODES = [500, 502, 503, 504]

@sleep_and_retry
@limits(calls=CALLS_PER_MINUTE, period=ONE_MINUTE)
def rate_limited_request(session: requests.Session, url: str, **kwargs) -> requests.Response:
    """
    Make a rate-limited HTTP request.
    
    Args:
        session: Requests session
        url: URL to request
        **kwargs: Additional arguments for requests
        
    Returns:
        Response object
    """
    response = session.get(url, **kwargs)
    response.raise_for_status()
    return response

def setup_output_directory() -> Path:
    """Create and return the output directory for reports"""
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    
    # Ensure base directories exist
    BASE_REPORTS_DIR.mkdir(exist_ok=True)
    DEBUG_DIR.mkdir(exist_ok=True)
    LOGS_DIR.mkdir(exist_ok=True)
    
    # Create timestamped directory for this run
    output_dir = BASE_REPORTS_DIR / timestamp
    output_dir.mkdir(exist_ok=True)
    
    # Set up logging directory with timestamp
    run_log_dir = LOGS_DIR / timestamp
    run_log_dir.mkdir(exist_ok=True)
    setup_logging(str(run_log_dir))
    
    return output_dir

def download_company_reports(company: str, ba: Bundesanzeiger, output_dir: Path, shared_pbar: tqdm = None) -> Tuple[Dict, Dict]:
    """
    Download reports for a single company with error handling and retries.
    
    Args:
        company: Name of the company
        ba: Bundesanzeiger instance
        output_dir: Directory to save reports
        shared_pbar: Optional progress bar for overall company progress
        
    Returns:
        Tuple of (reports dictionary, statistics dictionary)
    """
    company_dir = output_dir / company.replace(" ", "_").lower()
    company_dir.mkdir(exist_ok=True)
    
    stats = {
        "total_reports": 0,
        "successful_downloads": 0,
        "failed_downloads": 0,
        "total_size_kb": 0,
        "start_time": time.time(),
        "retry_count": 0,
        "html_errors": 0,
        "connection_errors": 0
    }
    
    try:
        logging.info(f"\n{'='*80}\nDownloading reports for {company}")
        
        # Get all reports with pagination
        reports = get_paginated_reports(company, ba)
        if not reports:
            logging.warning(f"No reports found for {company}")
            return {}, stats
            
        logging.info(f"Successfully fetched {len(reports)} reports for {company}")
        
        # Save raw reports data
        reports_dict = {str(i): report for i, report in enumerate(reports)}
        with open(company_dir / "reports.json", "w", encoding="utf-8") as f:
            json.dump(reports_dict, f, ensure_ascii=False, indent=2)
            
        stats["total_reports"] = len(reports)
        
        # Process each report
        for i, report in enumerate(reports):
            try:
                # Save individual report data
                report_file = company_dir / f"report_{i}.json"
                with open(report_file, "w", encoding="utf-8") as f:
                    json.dump(report, f, ensure_ascii=False, indent=2)
                
                stats["successful_downloads"] += 1
                stats["total_size_kb"] += report_file.stat().st_size / 1024
                
            except Exception as e:
                logging.error(f"Error saving report {i}: {str(e)}")
                stats["failed_downloads"] += 1
        
        # Calculate final statistics
        stats["duration"] = time.time() - stats["start_time"]
        stats["avg_size_kb"] = stats["total_size_kb"] / stats["successful_downloads"] if stats["successful_downloads"] > 0 else 0
        
        # Log summary
        logging.info(f"\nDownload summary for {company}:")
        logging.info(f"✓ Successfully saved: {stats['successful_downloads']} reports")
        logging.info(f"✗ Failed to save: {stats['failed_downloads']} reports")
        logging.info(f"🔄 Retry attempts: {stats['retry_count']}")
        logging.info(f"🌐 Connection errors: {stats['connection_errors']}")
        logging.info(f"🔍 HTML parsing errors: {stats['html_errors']}")
        logging.info(f"📊 Average report size: {stats['avg_size_kb']:.1f} KB")
        logging.info(f"⏱ Processing time: {stats['duration']:.1f} seconds")
        logging.info(f"📈 Processing rate: {stats['successful_downloads']/stats['duration']:.1f} reports/second")
        
        if shared_pbar:
            shared_pbar.update(1)
            
        return reports_dict, stats
        
    except Exception as e:
        logging.error(f"Error downloading reports for {company}: {str(e)}\n{traceback.format_exc()}")
        if shared_pbar:
            shared_pbar.update(1)
        return {}, stats

def parse_search_results(html_content: str) -> Tuple[List[Dict], Dict]:
    """
    Parse search results HTML and extract report information.
    
    Args:
        html_content: HTML content from search results page
        
    Returns:
        Tuple of (list of report dictionaries, pagination info dictionary)
    """
    soup = BeautifulSoup(html_content, 'html.parser')
    reports = []
    
    # Get pagination info
    pagination_info = {
        "current_page": 1,
        "total_pages": 1,
        "total_results": 0
    }
    
    # Extract total results
    result_info = soup.find('div', {'id': 'piwik_info'})
    if result_info and 'data-count' in result_info.attrs:
        pagination_info["total_results"] = int(result_info['data-count'])
    
    # Extract total pages
    page_count = soup.find('div', {'class': 'page_count'})
    if page_count and page_count.find('span'):
        try:
            pagination_info["total_pages"] = int(page_count.find('span').text)
        except ValueError:
            logging.warning("Could not parse total pages count")
    
    # Parse each result row
    for row in soup.find_all('div', {'class': 'row'}):
        try:
            # Skip rows that are part of subsidiary lists
            if 'subsidiary_list' in row.get('class', []):
                continue
                
            # Extract company info
            company_div = row.find('div', {'class': 'first'})
            if not company_div:
                continue
                
            company_parts = [p.strip() for p in company_div.stripped_strings]
            if len(company_parts) < 2:
                continue
                
            # Extract report type
            report_type_div = row.find('div', {'class': 'part'})
            report_type = report_type_div.text.strip() if report_type_div else ""
            
            # Extract report info and link
            info_div = row.find('div', {'class': 'info'})
            report_link = None
            report_title = ""
            if info_div and info_div.find('a'):
                report_link = info_div.find('a').get('href', '')
                report_title = info_div.find('a').text.strip()
            
            # Extract date
            date_div = row.find('div', {'class': 'date'})
            pub_date = date_div.text.strip() if date_div else ""
            
            report = {
                "company_name": company_parts[0],
                "company_location": company_parts[1] if len(company_parts) > 1 else "",
                "report_type": report_type,
                "title": report_title,
                "publication_date": pub_date,
                "url": report_link,
                "subsidiaries": []  # Will be filled if there's a subsidiary list
            }
            
            # Check for subsidiaries list in the next row
            next_row = row.find_next_sibling('div', {'class': 'row'})
            if next_row and 'subsidiary_list' in next_row.get('class', []):
                subsidiaries_div = next_row.find('div', {'class': 'info'})
                if subsidiaries_div:
                    report["subsidiaries"] = [s.strip() for s in subsidiaries_div.text.split(';')]
            
            reports.append(report)
            
        except Exception as e:
            logging.error(f"Error parsing result row: {str(e)}")
            continue
    
    return reports, pagination_info

def get_paginated_reports(company: str, ba: Bundesanzeiger, max_pages: int = None) -> List[Dict]:
    """
    Get reports for a company with pagination handling.
    
    Args:
        company: Company name to search for
        ba: Bundesanzeiger instance
        max_pages: Maximum number of pages to fetch (None for all)
        
    Returns:
        List of report dictionaries
    """
    all_reports = []
    page = 1
    
    # Create session with retry configuration
    session = requests.Session()
    retries = Retry(
        total=5,
        backoff_factor=1,
        status_forcelist=[500, 502, 503, 504]
    )
    session.mount('https://', HTTPAdapter(max_retries=retries))
    
    try:
        # Get first page
        search_url = ba.get_search_url(company, page)
        response = rate_limited_request(session, search_url)
        reports, pagination = parse_search_results(response.text)
        all_reports.extend(reports)
        
        total_pages = pagination["total_pages"]
        if max_pages:
            total_pages = min(total_pages, max_pages)
            
        # Fetch remaining pages
        for page in range(2, total_pages + 1):
            try:
                search_url = ba.get_search_url(company, page)
                response = rate_limited_request(session, search_url)
                page_reports, _ = parse_search_results(response.text)
                all_reports.extend(page_reports)
                
            except requests.exceptions.RequestException as e:
                logging.error(f"Error fetching page {page} for {company}: {str(e)}")
                continue
                
            except Exception as e:
                logging.error(f"Error processing page {page} for {company}: {str(e)}")
                continue
    
    except Exception as e:
        logging.error(f"Error fetching reports for {company}: {str(e)}")
        return []
        
    return all_reports

def main():
    """Main function to download reports for all companies in parallel."""
    output_dir = setup_output_directory()
    
    # Create Bundesanzeiger instances for parallel processing
    bundesanzeigers = [Bundesanzeiger() for _ in range(MAX_WORKERS)]
    
    # Track statistics
    total_stats = {
        "total_companies": len(COMPANIES),
        "successful_companies": 0,
        "failed_companies": 0,
        "total_reports": 0,
        "total_size_mb": 0,
        "total_retries": 0,
        "total_connection_errors": 0,
        "total_html_errors": 0,
        "start_time": time.time()
    }
    
    logging.info(f"Starting download for {len(COMPANIES)} companies using {MAX_WORKERS} workers")
    
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        with tqdm(total=len(COMPANIES), desc="Companies processed") as pbar:
            # Submit download jobs
            future_to_company = {
                executor.submit(
                    download_company_reports, 
                    company, 
                    bundesanzeigers[i % MAX_WORKERS],
                    output_dir,
                    pbar
                ): company for i, company in enumerate(COMPANIES)
            }
            
            # Process results as they complete
            for future in as_completed(future_to_company):
                company = future_to_company[future]
                try:
                    reports, stats = future.result()
                    
                    if reports:
                        total_stats["successful_companies"] += 1
                        total_stats["total_reports"] += stats["total_reports"]
                        total_stats["total_size_mb"] += stats["total_size_kb"] / 1024
                        total_stats["total_retries"] += stats["retry_count"]
                        total_stats["total_connection_errors"] += stats["connection_errors"]
                        total_stats["total_html_errors"] += stats["html_errors"]
                    else:
                        total_stats["failed_companies"] += 1
                        
                except Exception as e:
                    logging.error(f"Error processing company {company}: {str(e)}\n{traceback.format_exc()}")
                    total_stats["failed_companies"] += 1
    
    # Calculate and log final statistics
    duration = time.time() - total_stats["start_time"]
    reports_per_second = total_stats["total_reports"] / duration if duration > 0 else 0
    
    logging.info("\n" + "="*80)
    logging.info("Download Summary:")
    logging.info(f"✓ Successfully processed: {total_stats['successful_companies']} companies")
    logging.info(f"✗ Failed to process: {total_stats['failed_companies']} companies")
    logging.info(f"📊 Total reports downloaded: {total_stats['total_reports']}")
    logging.info(f"💾 Total data size: {total_stats['total_size_mb']:.1f} MB")
    logging.info(f"🌐 Total connection errors: {total_stats['total_connection_errors']}")
    logging.info(f"🔍 Total HTML parsing errors: {total_stats['total_html_errors']}")
    logging.info(f"⏱ Total processing time: {duration:.1f} seconds")
    logging.info(f"📈 Overall processing rate: {reports_per_second:.1f} reports/second")

if __name__ == "__main__":
    main() 