import logging.config
import os
from pathlib import Path

def setup_logging(log_dir: str = None):
    """
    Set up logging configuration with file and console handlers
    
    Args:
        log_dir: Optional directory for log files. If not provided,
                logs will only go to console.
    """
    # Get log level from environment variable, default to INFO
    log_level = os.environ.get('BUNDESANZEIGER_LOG_LEVEL', 'INFO').upper()
    
    config = {
        'version': 1,
        'disable_existing_loggers': False,
        'formatters': {
            'standard': {
                'format': '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
            },
            'detailed': {
                'format': '%(asctime)s - %(name)s - %(levelname)s - [%(filename)s:%(lineno)d] - %(message)s'
            }
        },
        'handlers': {
            'console': {
                'class': 'logging.StreamHandler',
                'level': log_level,
                'formatter': 'detailed' if log_level == 'DEBUG' else 'standard',
                'stream': 'ext://sys.stdout'
            }
        },
        'loggers': {
            '': {  # Root logger
                'handlers': ['console'],
                'level': log_level,
                'propagate': True
            },
            'deutschland.bundesanzeiger': {
                'handlers': ['console'],
                'level': log_level,
                'propagate': False
            }
        }
    }
    
    if log_dir:
        log_path = Path(log_dir)
        log_path.mkdir(parents=True, exist_ok=True)
        
        config['handlers']['file'] = {
            'class': 'logging.handlers.RotatingFileHandler',
            'level': 'DEBUG',  # Always keep debug level in file for troubleshooting
            'formatter': 'detailed',
            'filename': str(log_path / 'bundesanzeiger.log'),
            'maxBytes': 10485760,  # 10MB
            'backupCount': 5
        }
        
        # Add file handler to loggers
        config['loggers']['']['handlers'].append('file')
        config['loggers']['deutschland.bundesanzeiger']['handlers'].append('file')
    
    logging.config.dictConfig(config) 