import pytest
from unittest.mock import Mock, patch
from deutschland.bundesanzeiger import Bundesanzeiger
import requests
from tests.bundesanzeiger.test_bmw_error import create_mock_response

def test_connection_error_handling():
    ba = Bundesanzeiger()
    with patch('requests.Session.get') as mock_get:
        mock_get.side_effect = requests.exceptions.ConnectionError("Connection refused")
        
        with pytest.raises(ConnectionError) as exc_info:
            ba.get_reports("Test Company")
        assert "Connection refused" in str(exc_info.value)

def test_invalid_html_handling():
    ba = Bundesanzeiger()
    with patch('requests.Session.get') as mock_get:
        # Mock search form page with invalid HTML
        mock_get.return_value = create_mock_response("<invalid>html</invalid>")
        
        with pytest.raises(ValueError) as exc_info:
            ba.get_reports("Test Company")
        assert "Could not find search form on page" in str(exc_info.value)

def test_rate_limit_handling():
    ba = Bundesanzeiger()
    with patch('requests.Session.get') as mock_get:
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
        mock_search_form = create_mock_response(search_form_html)

        # Mock rate limit response
        mock_rate_limit_response = create_mock_response(
            "<html></html>",
            ok=False,
            status_code=429,
            url="https://example.com/rate-limit",
            reason="Too Many Requests"
        )

        mock_get.side_effect = [mock_search_form, mock_rate_limit_response]

        with pytest.raises(ConnectionError) as exc_info:
            ba.get_reports("Test Company")
        assert "Too Many Requests" in str(exc_info.value)

def test_captcha_retry():
    """Test handling of captcha during report retrieval"""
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
    mock_search_form = create_mock_response(search_form_html)

    # Mock search results page
    search_results_html = """
    <html>
        <body>
            <div class="search-result">
                <div class="company">Test Company</div>
                <div class="info">
                    <a href="https://example.com/content">Test Report</a>
                </div>
                <div class="date">01.01.2024</div>
            </div>
        </body>
    </html>
    """
    mock_search_results = create_mock_response(search_results_html)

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
    mock_captcha_response = create_mock_response(captcha_html)

    # Captcha image response
    mock_image_response = create_mock_response("")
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
    mock_final_response = create_mock_response(final_html)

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
    result = ba.get_reports("Test Company")
    assert len(result) == 1, "Expected one result after captcha verification"
    first_report = next(iter(result.values()))
    assert "Test report content" in first_report["report"]

def test_search_form_submission():
    """Test search form submission with new structure"""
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
                <input type="hidden" name="panelCategories:groupCategories" value="0"/>
            </form>
        </body>
    </html>
    """
    mock_search_form = create_mock_response(search_form_html)

    # Mock search results page
    search_results_html = """
    <html>
        <body>
            <div class="search-result">
                <div class="company">Test Company</div>
                <div class="info">
                    <a href="https://example.com/content">Test Report</a>
                </div>
                <div class="date">01.01.2024</div>
            </div>
        </body>
    </html>
    """
    mock_search_results = create_mock_response(search_results_html)

    # Configure mock to return different responses
    mock_session.get.side_effect = [
        mock_search_form,  # Search form page
        mock_search_results,  # Search results page
        mock_search_results,  # Content page
        mock_search_results,  # Content page
        mock_search_results  # Content page
    ]
    mock_session.post.return_value = mock_search_results

    # Test the search form submission
    result = ba.get_reports("Test Company")
    assert len(result) == 1, "Expected one result from search"
    first_report = next(iter(result.values()))
    assert first_report["company"] == "Test Company"
    assert "Test Report" in first_report["name"] 