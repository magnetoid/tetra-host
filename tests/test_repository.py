"""One repository, however its address is typed."""

import pytest

from app.services.repository import add_key_url, repository_of


@pytest.mark.parametrize("address", [
    "https://github.com/Acme/Shop", "https://github.com/acme/shop.git/", "git@github.com:acme/shop.git",
    "ssh://git@github.com/acme/shop", "github.com/acme/shop", "https://GitHub.com/acme/shop.git",
    "https://www.github.com/acme/shop", "git@github.com:/acme/shop.git",
])
def test_one_repository_however_it_is_typed(address):
    found = repository_of(address)
    assert found.key == "github.com/acme/shop"
    assert found.ssh_url == "ssh://git@github.com/acme/shop.git"


def test_another_host_keeps_its_user_port_and_capitals():
    found = repository_of("ssh://code@Git.example.com:2222/Acme/Shop.git")
    assert (found.key, found.port) == ("git.example.com:2222/Acme/Shop", 2222)
    assert found.ssh_url == "ssh://code@git.example.com:2222/Acme/Shop.git"


def test_scp_style_of_another_host():
    found = repository_of("git@git.example.com:acme/shop.git")
    assert found.key == "git.example.com/acme/shop"
    # Not ssh://…/acme/shop.git: that is a path from the top of the server, this one from the user's home.
    assert found.ssh_url == "git@git.example.com:acme/shop.git"


def test_scp_style_from_the_top_of_the_server():
    assert repository_of("git@git.example.com:/srv/shop.git").ssh_url == "ssh://git@git.example.com/srv/shop.git"


def test_the_way_the_path_ends_is_kept_where_it_may_matter():
    assert repository_of("git@git.example.com:acme/shop").ssh_url == "git@git.example.com:acme/shop"


@pytest.mark.parametrize("address", [
    "https://git.example.com/acme/shop", "not an address", "", "github.com", "git://git.example.com/a/b",
    "ssh://git@-oProxyCommand=x/a/b", "ssh://git@git.example.com:99999/a/b", "ssh://-x@git.example.com/a/b",
    "ssh://git@[::1/a/b", "ssh://git@git.example.com/a b",
])
def test_no_ssh_way_known(address):
    assert repository_of(address) is None


def test_where_the_key_goes():
    assert add_key_url(repository_of("github.com/acme/shop")) == "https://github.com/acme/shop/settings/keys/new"
    assert (
        add_key_url(repository_of("gitlab.com/a/b/c"))
        == "https://gitlab.com/a/b/c/-/settings/repository#js-deploy-keys-settings"
    )
    assert (
        add_key_url(repository_of("bitbucket.org/a/b")) == "https://bitbucket.org/a/b/admin/access-keys/"
    )
    assert add_key_url(repository_of("git@git.example.com:a/b")) == ""
