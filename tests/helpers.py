import re

ADMIN = ("admin", "brosch2027")


def free_slot(client):
    """Прв слободен датум и термин од страницата за достава."""
    page = client.get("/checkout/delivery").text
    d = re.search(r'name="d" value="([\d-]+)"', page).group(1)
    slot = re.search(r'name="slot" value="([^"]+)" checked', page).group(1)
    return d, slot


def checkout(client, email="kupuvac@primer.mk", slot=None, card="4242 4242 4242 4242", follow=False):
    d, free = free_slot(client)
    slot = slot or free
    client.post("/checkout/delivery", data={"d": d, "slot": slot, "name": "Тест Купувач", "email": email, "street": "ул. Тест 1", "city": "Скопје"})
    return client.post("/checkout/pay", data={"card_number": card}, follow_redirects=follow)


def order_id_from(location: str) -> int:
    return int(re.search(r"/order/(\d+)", location).group(1))
