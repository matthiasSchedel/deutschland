import json
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from .bundesanzeiger import Bundesanzeiger, Report
from .logging_config import setup_logging

logger = logging.getLogger(__name__)

class DataCollector:
    def __init__(self, output_dir: str = "collected_data", page_limit: int = 5):
        """
        Initialize the data collector.
        
        Args:
            output_dir: Directory where collected data will be stored
            page_limit: Maximum number of pages to fetch per company
        """
        self.output_dir = Path(output_dir)
        self.page_limit = page_limit
        self.bundesanzeiger = Bundesanzeiger()
        
        # Create output directory if it doesn't exist
        self.output_dir.mkdir(parents=True, exist_ok=True)
        
        # Set up logging
        setup_logging()
        
    def collect_company_data(self, company_name: str) -> Optional[List[Report]]:
        """
        Collect data for a single company.
        
        Args:
            company_name: Name of the company to collect data for
            
        Returns:
            List of Report objects if successful, None if failed
        """
        try:
            logger.info(f"Collecting data for company: {company_name}")
            
            # Generate safe filename from company name
            safe_name = "".join(c for c in company_name if c.isalnum() or c in (' ', '-', '_')).strip()
            safe_name = safe_name.replace(' ', '_')
            
            # Check if we already have data for this company
            output_file = self.output_dir / f"{safe_name}_{datetime.now().strftime('%Y%m%d')}.json"
            if output_file.exists():
                logger.info(f"Data already exists for {company_name}, skipping...")
                return None
            
            # Fetch reports
            result = self.bundesanzeiger.get_reports(company_name, page_limit=self.page_limit)
            
            if not result or 'entries' not in result:
                logger.warning(f"No data found for company: {company_name}")
                return None
                
            reports = result['entries']
            
            # Save to file
            with open(output_file, 'w', encoding='utf-8') as f:
                json.dump(
                    {
                        'company_name': company_name,
                        'collection_date': datetime.now().isoformat(),
                        'reports': [report.to_dict() for report in reports]
                    },
                    f,
                    ensure_ascii=False,
                    indent=2
                )
            
            logger.info(f"Successfully collected {len(reports)} reports for {company_name}")
            return reports
            
        except Exception as e:
            logger.error(f"Error collecting data for {company_name}: {str(e)}")
            return None
            
    def collect_companies_data(self, company_names: List[str]):
        """
        Collect data for multiple companies.
        
        Args:
            company_names: List of company names to collect data for
        """
        total = len(company_names)
        for i, company in enumerate(company_names, 1):
            logger.info(f"Processing company {i}/{total}: {company}")
            self.collect_company_data(company)
            
def main():
    # Example usage
    collector = DataCollector(output_dir="collected_data", page_limit=5)
    
    # Example list of companies
    companies = [
        "Volkswagen AG",
        "Siemens AG",
        "Deutsche Bank AG"
    ]
    
    collector.collect_companies_data(companies)

if __name__ == "__main__":
    main() 