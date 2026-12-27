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
    assert (found.key, found.port) == ("ssh://code@git.example.com:2222/Acme/Shop", 2222)
    assert found.ssh_url == "ssh://code@git.example.com:2222/Acme/Shop.git"


def test_scp_style_of_another_host():
    found = repository_of("git@git.example.com:acme/shop.git")
    assert found.key == "git@git.example.com:acme/shop"
    # Not ssh://…/acme/shop.git: that is a path from the top of the server, this one from the user's home.
    assert found.ssh_url == "git@git.example.com:acme/shop.git"


def test_scp_style_from_the_top_of_the_server():
    assert repository_of("git@git.example.com:/srv/shop.git").ssh_url == "ssh://git@git.example.com/srv/shop.git"


def test_other_users_and_other_places_on_a_host_are_other_repositories():
    """Its rules aren't known: with plain ssh, each user has a home, and so other repositories."""
    typed = [
        "ssh://alice@git.example.com/shop.git", "ssh://bob@git.example.com/shop.git", "ssh://bob@git.example.com:2222/shop.git",
        "bob@git.example.com:shop.git", "bob@git.example.com:2222/shop.git", "alice@git.example.com:shop.git",
    ]
    assert len({repository_of(address).key for address in typed}) == len(typed)


@pytest.mark.parametrize("address", [
    "ssh://code@Git.example.com:2222/Acme/Shop.git", "git@git.example.com:acme/shop", "git@git.example.com:/srv/shop.git",
    "github.com/Acme/shop",
])
def test_a_key_is_an_address_too(address):
    found = repository_of(address)
    again = repository_of(found.key)
    assert (again.key, again.host, again.port, again.user) == (found.key, found.host, found.port, found.user)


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
