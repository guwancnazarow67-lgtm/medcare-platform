"""GPS masofa, yetkazib berish narxi, dori nomi kaliti, dorixona reytingi."""
import unittest

from app.core.geo import parse_coord, valid_coords, haversine_km, delivery_fee, format_distance
from app.core.search import drug_key
from app.core.dispatch import OfferLine, PharmacyOffer, rank_options


class GeoTests(unittest.TestCase):
    def test_haversine_known_distances(self):
        # Toshkent (Amir Temur xiyoboni) -> Samarqand (Registon): ~ 270 km
        d = haversine_km(41.3111, 69.2797, 39.6542, 66.9758)
        self.assertTrue(260 < d < 285, d)
        self.assertAlmostEqual(haversine_km(41.3, 69.2, 41.3, 69.2), 0.0, places=6)
        self.assertAlmostEqual(haversine_km(41.3, 69.2, 41.4, 69.3), haversine_km(41.4, 69.3, 41.3, 69.2), places=9)
        self.assertAlmostEqual(haversine_km(41.30, 69.2, 41.31, 69.2), 1.112, delta=0.01)       # 0.01 daraja ~ 1.11 km

    def test_parse_coord(self):
        self.assertEqual(parse_coord("41,311"), 41.311)
        self.assertEqual(parse_coord(" 69.24 "), 69.24)
        for bad in (None, "", "abc", "nan", "inf", True, "1e999"):
            self.assertIsNone(parse_coord(bad), repr(bad))

    def test_valid_coords(self):
        self.assertTrue(valid_coords(41.31, 69.24))
        for bad in ((91, 0.5), (-91, 10), (10, 181), (10, -181), (None, 5), (5, None), (0, 0)):
            self.assertFalse(valid_coords(*bad), bad)

    def test_delivery_fee(self):
        self.assertEqual(delivery_fee(0, 5000, 1500, 30000), 5000)
        self.assertEqual(delivery_fee(2.0, 5000, 1500, 30000), 8000)        # 5000 + 3000
        self.assertEqual(delivery_fee(2.1, 5000, 1500, 30000), 8500)        # 8150 -> yuqoriga yaxlitlanadi
        self.assertEqual(delivery_fee(50, 5000, 1500, 30000), 30000)        # maksimumdan oshmaydi
        self.assertEqual(delivery_fee(None, 5000, 1500, 30000), 5000)       # masofa noma'lum
        self.assertEqual(delivery_fee(-3, 5000, 1500, 30000), 5000)         # manfiy masofa e'tiborga olinmaydi

    def test_format_distance(self):
        self.assertEqual(format_distance(None), "—")
        self.assertEqual(format_distance(2.46), "2.5 km")
        self.assertEqual(format_distance(0.45), "450 m")
        self.assertEqual(format_distance(0.001), "10 m")


class DrugKeyTests(unittest.TestCase):
    def test_same_drug_different_spelling(self):
        keys = {drug_key(x) for x in ("Paratsetamol 500 mg", "PARATSETAMOL  500mg.", "paratsetamol 500 Mg")}
        self.assertEqual(len(keys), 1)

    def test_different_drugs_differ(self):
        self.assertNotEqual(drug_key("Paratsetamol 500 mg"), drug_key("Paratsetamol 250 mg"))
        self.assertNotEqual(drug_key("Nurofen"), drug_key("Nurofen Forte"))

    def test_apostrophes_and_empty(self):
        self.assertEqual(drug_key("O‘zbek  dori"), drug_key("ozbek dori"))
        self.assertEqual(drug_key(None), "")
        self.assertEqual(drug_key("  ..  "), "")


def L(key, price, qty=1, mid=1):
    return OfferLine(key, key.title(), mid, price, qty, 99)


def offer(pid, dist, lines, missing=()):
    return PharmacyOffer(pid, f"Dorixona {pid}", dist, tuple(lines), tuple(missing))


class RankingTests(unittest.TestCase):
    def test_nearest_complete_first_but_recommendation_balances_price(self):
        offers = [offer(1, 0.5, [L("a", 20000), L("b", 20000)]),            # eng yaqin, qimmat
                  offer(2, 1.0, [L("a", 10000), L("b", 10000)]),            # biroz uzoq, 2 baravar arzon
                  offer(3, 5.0, [L("a", 11000), L("b", 11000)])]            # uzoq
        ranked = rank_options(offers, 2, max_km=15)
        self.assertEqual([r.offer.pharmacy_id for r in ranked], [1, 2, 3])           # masofa bo'yicha
        self.assertTrue(ranked[0].nearest and not ranked[0].cheapest)
        self.assertTrue(ranked[1].cheapest)
        self.assertEqual([r.offer.pharmacy_id for r in ranked if r.recommended], [2])  # masofa+narx balansi

    def test_partial_availability_ranked_after_complete(self):
        offers = [offer(1, 0.2, [L("a", 5000)], missing=["b"]),                         # eng yaqin, lekin b yo'q
                  offer(2, 3.0, [L("a", 5000), L("b", 6000)])]
        ranked = rank_options(offers, 2, max_km=15)
        self.assertEqual([r.offer.pharmacy_id for r in ranked], [2, 1])
        self.assertTrue(ranked[0].complete and not ranked[1].complete)
        self.assertFalse(ranked[1].recommended)                                          # to'liq bo'lmaganini tavsiya qilmaydi

    def test_fewer_missing_items_first_among_partials(self):
        offers = [offer(1, 1.0, [L("a", 1)], missing=["b", "c"]), offer(2, 9.0, [L("a", 1), L("b", 1)], missing=["c"])]
        self.assertEqual([r.offer.pharmacy_id for r in rank_options(offers, 3, max_km=15)], [2, 1])

    def test_out_of_delivery_radius_goes_last_and_is_not_recommended(self):
        offers = [offer(1, 30.0, [L("a", 1000)]), offer(2, 8.0, [L("a", 9000)])]
        ranked = rank_options(offers, 1, max_km=15)
        self.assertEqual([r.offer.pharmacy_id for r in ranked], [2, 1])
        self.assertFalse(ranked[1].deliverable)
        self.assertEqual([r.offer.pharmacy_id for r in ranked if r.recommended], [2])

    def test_unknown_distance_ranked_after_known_and_still_selectable(self):
        offers = [offer(1, None, [L("a", 1000)]), offer(2, 4.0, [L("a", 3000)])]
        ranked = rank_options(offers, 1, max_km=15)
        self.assertEqual([r.offer.pharmacy_id for r in ranked], [2, 1])
        self.assertTrue(ranked[1].deliverable)

    def test_single_option_is_recommended(self):
        ranked = rank_options([offer(7, 2.0, [L("a", 500)])], 1, max_km=15)
        self.assertTrue(ranked[0].recommended and ranked[0].nearest and ranked[0].cheapest)

    def test_no_complete_option_means_no_recommendation(self):
        ranked = rank_options([offer(1, 1.0, [], missing=["a"])], 1, max_km=15)
        self.assertFalse(any(r.recommended for r in ranked))
        self.assertEqual(rank_options([], 2, max_km=15), [])

    def test_empty_cart_is_never_complete(self):
        self.assertFalse(rank_options([offer(1, 1.0, [])], 0, max_km=15)[0].complete)

    def test_tie_is_deterministic(self):
        offers = [offer(5, 1.0, [L("a", 100)]), offer(3, 1.0, [L("a", 100)])]
        self.assertEqual([r.offer.pharmacy_id for r in rank_options(offers, 1)], [3, 5])


if __name__ == "__main__":
    unittest.main()
