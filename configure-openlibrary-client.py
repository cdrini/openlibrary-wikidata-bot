"""
Save Open Library credentials for olclient from the USERNAME (archive.org
email) and PASSWORD environment variables. Does what `ol --configure` does,
which can only read the password from a prompt.
"""
import os

import internetarchive as ia
from olclient import OpenLibrary
from olclient.config import Config, Credentials


def configure_openlibrary_client(email: str, password: str) -> None:
    """
    Fetch the account's archive.org S3 keys and save them to olclient's config.

    :param email: archive.org account email
    :param password: archive.org account password
    """
    ia.configure(email, password, host='archive.org')
    s3 = ia.config.get_config()['s3']
    # Logs in to Open Library, raising if the keys are rejected
    OpenLibrary(credentials=Credentials(**s3))

    config_tool = Config()
    config = config_tool._get_config()
    config['s3'] = s3
    config_tool.update(config)


if __name__ == '__main__':
    configure_openlibrary_client(os.environ['USERNAME'], os.environ['PASSWORD'])
    print('Successfully configured')
