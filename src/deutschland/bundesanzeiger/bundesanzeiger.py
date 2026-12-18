import hashlib
import json
import logging
import time
from io import BytesIO
from typing import Dict, Optional
from urllib.parse import quote_plus

import dateparser
import numpy as np
import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from deutschland.config import Config, module_config

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

class Report:
    __slots__ = ["date", "name", "content_url", "company", "report", "raw_report"]

    def __init__(self, date, name, content_url, company, report=None, raw_report=None):
        self.date = date
        self.name = name
        self.content_url = content_url
        self.company = company
        self.report = report
        self.raw_report = raw_report

    def to_dict(self):
        return {
            "date": self.date,
            "name": self.name,
            "company": self.company,
            "report": self.report,
            "raw_report": self.raw_report,
        }

    def to_hash(self):
        """MD5 hash of a the report."""

        dhash = hashlib.md5()

        entry = {
            "date": self.date.isoformat(),
            "name": self.name,
            "company": self.company,
            "report": self.report,
        }

        encoded = json.dumps(entry, sort_keys=True).encode("utf-8")
        dhash.update(encoded)

        return dhash.hexdigest()


class Bundesanzeiger:
    __slots__ = ["session", "model", "captcha_callback", "_config", "_last_request_time"]

    # Rate limiting constants
    MIN_REQUEST_INTERVAL = 1.0  # seconds between requests
    MAX_RETRIES = 3
    RETRY_BACKOFF = 1
    RETRY_STATUS_CODES = [429, 500, 502, 503, 504]

    def __init__(self, on_captach_callback=None, config: Config = None):
        if config is None:
            self._config = module_config
        else:
            self._config = config

        self.session = self._setup_session()
        self._last_request_time = 0

        if on_captach_callback:
            self.callback = on_captach_callback
        else:
            import deutschland.bundesanzeiger.model
            self.model = deutschland.bundesanzeiger.model.load_model()
            self.captcha_callback = self.__solve_captcha

    def _setup_session(self) -> requests.Session:
        """Configure session with retries and headers"""
        session = requests.Session()
        
        # Configure retry strategy
        retry_strategy = Retry(
            total=self.MAX_RETRIES,
            backoff_factor=self.RETRY_BACKOFF,
            status_forcelist=self.RETRY_STATUS_CODES
        )
        adapter = HTTPAdapter(max_retries=retry_strategy)
        session.mount("http://", adapter)
        session.mount("https://", adapter)

        # Set default headers
        session.headers.update({
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8",
            "Accept-Language": "de-DE,de;q=0.9,en-US;q=0.8,en;q=0.7",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/92.0.4515.131 Safari/537.36",
        })

        if self._config.proxy_config is not None:
            session.proxies.update(self._config.proxy_config)

        # Accept cookies
        self._accept_cookies(session)
            
        return session

    def _accept_cookies(self, session: requests.Session):
        """Accept cookies on the website"""
        try:
            # Get initial page to receive cookie consent form
            initial_response = session.get("https://www.bundesanzeiger.de")
            initial_response.raise_for_status()
            
            # Accept all cookies by sending the consent
            consent_response = session.post(
                "https://www.bundesanzeiger.de/pub/de/start?0",
                data={
                    "cc_all": "Allen zustimmen",  # Accept all button value
                },
                headers={
                    "Content-Type": "application/x-www-form-urlencoded",
                }
            )
            consent_response.raise_for_status()
            
            # Set the cookie consent cookie
            session.cookies.set("cc", "1628606977-805e172265bfdbde-10", domain="bundesanzeiger.de", path="/")
            
            logger.info("Successfully accepted cookies")
        except Exception as e:
            logger.warning(f"Failed to accept cookies: {str(e)}")
            # Continue anyway as we might still be able to access some content

    def _rate_limit(self):
        """Implement rate limiting between requests"""
        now = time.time()
        time_since_last = now - self._last_request_time
        if time_since_last < self.MIN_REQUEST_INTERVAL:
            time.sleep(self.MIN_REQUEST_INTERVAL - time_since_last)
        self._last_request_time = time.time()

    def __get_response(self, url: str) -> requests.Response:
        """Send a request to a URL with rate limiting and error handling"""
        self._rate_limit()
        
        try:
            response = self.session.get(url)
            response.raise_for_status()
            return response
        except requests.exceptions.RequestException as e:
            logger.error(f"Request failed for URL {url}: {str(e)}")
            if isinstance(e, requests.exceptions.HTTPError) and e.response.status_code == 429:
                raise ConnectionError(f"Rate limit exceeded: {str(e)}")
            raise ConnectionError(f"Failed to connect to {url}: {str(e)}")

    def __find_all_entries_on_page(self, page_content: str) -> list:
        """Parse entries from page with error handling"""
        try:
            soup = BeautifulSoup(page_content, "html.parser")
            entries = []
            
            # Find the result container
            result_container = soup.find("div", {"class": "result_container"})
            if not result_container:
                logger.debug("HTML content received:")
                logger.debug("-" * 80)
                logger.debug(page_content[:2000] + "..." if len(page_content) > 2000 else page_content)
                logger.debug("-" * 80)
                logger.debug("Found divs with classes:")
                for div in soup.find_all("div", class_=True):
                    logger.debug(f"- {div.get('class')}")
                raise ValueError("Failed to parse HTML: result container not found")

            # Find all result rows
            result_rows = result_container.find_all("div", {"class": "row"})
            if not result_rows:
                raise ValueError("Failed to parse HTML: result rows not found")

            for row in result_rows:
                try:
                    # Skip header row
                    if "sticky-top" in row.get("class", []) or "back" in row.get("class", []):
                        continue
                        
                    # Extract company name
                    first_div = row.find("div", {"class": "first"})
                    if not first_div:
                        continue
                    company_name = first_div.get_text(strip=True).split('\n')[0]
                    
                    # Extract link and title
                    info_div = row.find("div", {"class": "info"})
                    if not info_div:
                        continue
                    link_element = info_div.find("a")
                    if not link_element:
                        continue
                    entry_link = link_element.get("href")
                    entry_name = link_element.text.strip()
                    
                    # Extract date
                    date_div = row.find("div", {"class": "date"})
                    if not date_div:
                        continue
                    date_text = date_div.text.strip()
                    date = dateparser.parse(date_text, languages=["de"])
                    if not date:
                        logger.warning(f"Failed to parse date: {date_text}")
                        continue
                    
                    entries.append(Report(date, entry_name, entry_link, company_name))
                except Exception as e:
                    logger.warning(f"Failed to parse search result: {str(e)}")
                    logger.debug(f"Problematic result HTML:")
                    logger.debug(row.prettify())
                    continue
                    
            return entries
        except Exception as e:
            logger.error(f"Failed to parse page content: {str(e)}")
            
            # Save the problematic HTML for debugging
            timestamp = time.strftime("%Y%m%d_%H%M%S")
            debug_file = f"debug_html_{timestamp}.html"
            try:
                with open(debug_file, "w", encoding="utf-8") as f:
                    f.write(page_content)
                logger.info(f"Saved problematic HTML to {debug_file}")
            except Exception as save_error:
                logger.warning(f"Failed to save debug HTML: {str(save_error)}")
            
            raise ValueError(f"Failed to parse HTML: {str(e)}")

    def _parse_entry_row(self, row) -> Optional[Report]:
        """Parse a single entry row with validation"""
        info_element = row.find("div", {"class": "info"})
        if not info_element:
            return None

        link_element = info_element.find("a")
        if not link_element:
            return None

        entry_link = link_element.get("href")
        entry_name = link_element.contents[0].strip()

        date_element = row.find("div", {"class": "date"})
        if not date_element:
            return None

        date = dateparser.parse(date_element.contents[0], languages=["de"])
        if not date:
            logger.warning(f"Failed to parse date: {date_element.contents[0]}")
            return None

        company_name_element = row.find("div", {"class": "first"})
        if not company_name_element:
            return None

        company_name = company_name_element.contents[0].strip()
        return Report(date, entry_name, entry_link, company_name)

    def __solve_captcha(self, image_data: bytes):
        import deutschland.bundesanzeiger.model

        image = BytesIO(image_data)
        image_arr = deutschland.bundesanzeiger.model.load_image_arr(image)
        image_arr = image_arr.reshape((1, 50, 250, 1)).astype(np.float32)

        prediction = self.model.run(None, {"captcha": image_arr})[0][0]
        prediction_str = deutschland.bundesanzeiger.model.prediction_to_str(prediction)

        return prediction_str

    def __is_captcha_needed(self, entry_content: str):
        soup = BeautifulSoup(entry_content, "html.parser")
        return not bool(soup.find("div", {"class": "publication_container"}))

    def __generate_result_for_page(self, content: str):
        """iterate through all results and try to fetch single reports"""
        result = {}
        entries = self.__find_all_entries_on_page(content)
        
        for entry in entries:
            try:
                get_element_response = self.__get_response(entry.content_url)

                if self.__is_captcha_needed(get_element_response.text):
                    soup = BeautifulSoup(get_element_response.text, "html.parser")
                    captcha_wrapper = soup.find("div", {"class": "captcha_wrapper"})
                    if not captcha_wrapper:
                        logger.warning(f"No captcha wrapper found for {entry.content_url}, skipping entry")
                        continue
                        
                    captcha_image_src = captcha_wrapper.find("img")["src"]
                    img_response = self.__get_response(captcha_image_src)
                    captcha_result = self.captcha_callback(img_response.content)
                    captcha_endpoint_url = soup.find_all("form")[1]["action"]
                    get_element_response = self.session.post(
                        captcha_endpoint_url,
                        data={"solution": captcha_result, "confirm-button": "OK"},
                    )

                content_soup = BeautifulSoup(get_element_response.text, "html.parser")
                content_element = content_soup.find(
                    "div", {"class": "publication_container"}
                )

                if not content_element:
                    logger.warning(f"No publication container found for {entry.content_url}, skipping entry")
                    continue

                entry.report = content_element.text
                entry.raw_report = content_element.prettify()

                result[entry.to_hash()] = entry.to_dict()
            except Exception as e:
                logger.warning(f"Failed to process entry {entry.content_url}: {str(e)}")
                continue

        return result

    def __get_next_page_link(self, content: str):
        """Get the next page link from pagination"""
        soup = BeautifulSoup(content, "html.parser")
        
        # Look for pagination in the new structure
        pagination = soup.find("div", {"class": "pagination"})
        if not pagination:
            return None
            
        # Find the active page
        active_page = pagination.find("li", {"class": "active"})
        if not active_page:
            return None
            
        # Get the next page link
        next_page = active_page.find_next_sibling("li")
        if not next_page:
            return None
            
        next_link = next_page.find("a")
        if not next_link:
            return None
            
        return next_link.get("href")

    def __generate_result(self, url: str, page_limit: int):
        results = dict()
        pages = 0
        while url is not None and pages < page_limit:
            try:
                content = self.__get_response(url)
                if not content.ok:
                    raise ConnectionError(f"Request failed: {content.reason}")
                
                logger.debug(f"Fetching page {pages + 1} from URL: {url}")
                logger.debug(f"Response status: {content.status_code}")
                logger.debug(f"Response headers: {dict(content.headers)}")
                
                result_for_page = self.__generate_result_for_page(content.text)
                results.update(**result_for_page)
                url = self.__get_next_page_link(content.text)
                pages += 1
            except Exception as e:
                logger.error(f"Failed to process page {pages + 1}: {str(e)}")
                # Save the problematic response
                timestamp = time.strftime("%Y%m%d_%H%M%S")
                debug_file = f"debug_response_{timestamp}.html"
                try:
                    with open(debug_file, "w", encoding="utf-8") as f:
                        f.write(content.text)
                    logger.info(f"Saved problematic response to {debug_file}")
                except Exception as save_error:
                    logger.warning(f"Failed to save debug response: {str(save_error)}")
                raise
        return results

    def get_reports(self, company_name: str, page_limit: int = 5) -> Dict:
        """
        Get reports for a company with improved error handling and logging
        """
        logger.info(f"Fetching reports for company: {company_name}")
        
        try:
            # Get the search page
            search_url = "https://www.bundesanzeiger.de/pub/de/suchen2"
            response = self.__get_response(search_url)
            
            # Save search page for debugging
            timestamp = time.strftime("%Y%m%d_%H%M%S")
            with open(f"search_page_{timestamp}.html", "w", encoding="utf-8") as f:
                f.write(response.text)
            logger.info(f"Saved search page HTML to search_page_{timestamp}.html")
            
            # Find the search form
            soup = BeautifulSoup(response.text, "html.parser")
            search_form = soup.find("form", {"class": "search-form"})
            if not search_form:
                raise ValueError("Could not find search form on page")
                
            # Get the form action URL and required fields
            form_action = search_form.get("action", search_url)
            
            # Prepare search data
            search_data = {
                "fulltext": company_name,
                "panelCategories:groupCategories": "0",  # All categories
                "search-button": "Suchen"
            }
            
            # Submit search
            search_response = self.session.post(form_action, data=search_data)
            search_response.raise_for_status()
            
            # Save response for debugging
            with open(f"search_response_{timestamp}.html", "w", encoding="utf-8") as f:
                f.write(search_response.text)
            logger.info(f"Saved search response HTML to search_response_{timestamp}.html")
            
            # Process results
            results = {}
            try:
                results = self.__generate_result_for_page(search_response.text)
            except Exception as e:
                logger.error(f"Failed to process page 1: {str(e)}")
                # Save problematic response
                with open(f"debug_response_{timestamp}.html", "w", encoding="utf-8") as f:
                    f.write(search_response.text)
                logger.info(f"Saved problematic response to debug_response_{timestamp}.html")
                raise
                
            return {"entries": results}
            
        except Exception as e:
            logger.error(f"Failed to generate results for {company_name}: {str(e)}")
            raise ValueError(str(e))


if __name__ == "__main__":
    ba = Bundesanzeiger()
    reports = ba.get_reports("Deutsche Bahn AG")
    print(reports.keys(), len(reports))
