"""
Print HTTPS_PROXY with the HTTPS_PROXY_USERNAME and HTTPS_PROXY_PASSWORD
environment variables added as its login. They're URL-encoded, so any
character is safe in the URL.
"""
import os
import sys
from urllib.parse import quote, urlsplit


def add_proxy_credentials(proxy_url: str, username: str, password: str) -> str:
    """
    Return proxy_url with username and password as its login, replacing any
    login already in it.

    :param proxy_url: proxy URL, e.g. http://proxy.example:3128
    :param username: proxy username
    :param password: proxy password
    """
    parts = urlsplit(proxy_url)
    if not parts.hostname:
        raise ValueError('HTTPS_PROXY must be a proxy URL like http://host:port')
    host = parts.netloc.rpartition('@')[2]
    login = f'{quote(username, safe="")}:{quote(password, safe="")}'
    return parts._replace(netloc=f'{login}@{host}').geturl()


if __name__ == '__main__':
    try:
        print(add_proxy_credentials(
            os.environ.get('HTTPS_PROXY', ''),
            os.environ['HTTPS_PROXY_USERNAME'],
            os.environ['HTTPS_PROXY_PASSWORD'],
        ))
    except ValueError as e:
        sys.exit(str(e))
