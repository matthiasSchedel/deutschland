import os
import pytest
from unittest.mock import Mock, patch, PropertyMock
from deutschland.bundesanzeiger import Bundesanzeiger
import requests

def create_mock_response(html_content, ok=True, status_code=200, url="https://example.com", reason="OK"):
    """Helper function to create a mock response with proper attributes"""
    mock_response = Mock(spec=requests.Response)
    mock_response.ok = ok
    mock_response.text = html_content
    mock_response.status_code = status_code
    mock_response.url = url
    mock_response.reason = reason
    mock_response.headers = {
        "Content-Type": "text/html",
        "Server": "Apache",
        "Date": "Thu, 21 Mar 2024 22:24:13 GMT"
    }
    return mock_response

def test_bmw_no_captcha_wrapper():
    """Test handling of missing captcha wrapper in response"""
    ba = Bundesanzeiger()
    
    # Mock the session and response
    mock_session = Mock()
    mock_session.cookies = {}
    
    # Mock search form page
    search_form_html = """
    <html>
        <body>
            <form class="search-form">
                <input type="hidden" name="wicket:interface" value="123"/>
                <input type="hidden" name="wicket:version" value="456"/>
            </form>
        </body>
    </html>
    """
    mock_search_form = create_mock_response(search_form_html, url="https://www.bundesanzeiger.de/pub/de/suche")
    
    # Mock search results page
    search_results_html = """
    <html>
        <body>
            <div class="search-result">
                <div class="company">BMW AG</div>
                <div class="info">
                    <a href="https://example.com/content">Content Link</a>
                </div>
                <div class="date">21.03.2024</div>
            </div>
        </body>
    </html>
    """
    mock_search_results = create_mock_response(search_results_html, url="https://www.bundesanzeiger.de/pub/de/suche/results")
    
    # Configure mock to return different responses
    mock_session.get.side_effect = [
        mock_search_form,  # Search form page
        mock_search_results,  # Search results page
        mock_search_results,  # Content page
        mock_search_results,  # Content page
        mock_search_results  # Content page
    ]
    ba.session = mock_session

    # Test that it handles the flow gracefully
    result = ba.get_reports("BMW AG")
    assert result == {}, "Expected empty dict when no valid entries found"

def test_bmw_with_captcha():
    """Test successful handling of captcha"""
    ba = Bundesanzeiger()
    
    # Mock the session and responses
    mock_session = Mock()
    mock_session.cookies = {}
    
    # Mock search form page
    search_form_html = """
    <html>
        <body>
            <form class="search-form">
                <input type="hidden" name="wicket:interface" value="123"/>
                <input type="hidden" name="wicket:version" value="456"/>
            </form>
        </body>
    </html>
    """
    mock_search_form = create_mock_response(search_form_html, url="https://www.bundesanzeiger.de/pub/de/suche")
    
    # Mock search results page
    search_results_html = """
    <html>
        <body>
            <div class="search-result">
                <div class="company">BMW AG</div>
                <div class="info">
                    <a href="https://example.com/content">Test Report</a>
                </div>
                <div class="date">01.01.2024</div>
            </div>
        </body>
    </html>
    """
    mock_search_results = create_mock_response(search_results_html, url="https://www.bundesanzeiger.de/pub/de/suche/results")
    
    # Content page with captcha
    captcha_html = """
    <html>
        <body>
            <div class="captcha_wrapper">
                <img src="https://example.com/captcha.jpg"/>
            </div>
            <form action="https://example.com/verify">
            </form>
            <form action="https://example.com/captcha">
                <input type="hidden" name="solution" value=""/>
                <input type="submit" name="confirm-button" value="OK"/>
            </form>
        </body>
    </html>
    """
    mock_captcha_response = create_mock_response(captcha_html, url="https://example.com/content")
    
    # Captcha image response
    mock_image_response = create_mock_response("", url="https://example.com/captcha.jpg")
    mock_image_response.content = b"captcha_image_content"
    
    # Final content response after captcha
    final_html = """
    <html>
        <body>
            <div class="publication_container">
                Test report content
            </div>
        </body>
    </html>
    """
    mock_final_response = create_mock_response(final_html, url="https://example.com/content")
    
    # Configure mock to return different responses
    mock_session.get.side_effect = [
        mock_search_form,  # Search form page
        mock_search_results,  # Search results page
        mock_captcha_response,  # Content page with captcha
        mock_image_response,  # Captcha image
        mock_final_response  # Final content after captcha
    ]
    mock_session.post.return_value = mock_final_response
    
    # Mock captcha callback
    ba.captcha_callback = Mock(return_value="12345")
    ba.session = mock_session
    
    # Test the full flow
    result = ba.get_reports("BMW AG")
    assert len(result) == 1, "Expected one result after captcha verification"
    
    # Get the first (and only) value from the result dictionary
    report = next(iter(result.values()))
    assert report["company"] == "BMW AG"
    assert report["report"].strip() == "Test report content", "Report content should match after stripping whitespace"

def test_bmw_alternative_structure():
    """Test handling of alternative HTML structure"""
    ba = Bundesanzeiger()
    
    # Mock the session and response
    mock_session = Mock()
    mock_session.cookies = {}
    
    # Mock search form page
    search_form_html = """
    <html>
        <body>
            <form class="search-form">
                <input type="hidden" name="wicket:interface" value="123"/>
                <input type="hidden" name="wicket:version" value="456"/>
            </form>
        </body>
    </html>
    """
    mock_search_form = create_mock_response(search_form_html, url="https://www.bundesanzeiger.de/pub/de/suche")
    
    # Mock search results page with alternative structure
    search_results_html = """
    <html>
        <body>
            <div class="result_container">
                <div class="row">
                    <div class="first">BMW AG</div>
                    <div class="info">
                        <a href="https://example.com/content">Content Link</a>
                        <span>21.03.2024</span>
                    </div>
                </div>
            </div>
        </body>
    </html>
    """
    mock_search_results = create_mock_response(search_results_html, url="https://www.bundesanzeiger.de/pub/de/suche/results")
    
    # Configure mock to return different responses
    mock_session.get.side_effect = [
        mock_search_form,  # Search form page
        mock_search_results,  # Search results page
        mock_search_results,  # Content page
        mock_search_results,  # Content page
        mock_search_results  # Content page
    ]
    ba.session = mock_session

    # Test that it handles the flow gracefully
    result = ba.get_reports("BMW AG")
    assert result == {}, "Expected empty dict when no valid entries found" 