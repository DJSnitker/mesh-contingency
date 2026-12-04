import unittest

from mesh_contingency.streets import StreetFinder, distance_text, road_name, same_road

# A small town: Main St runs east-west along 32.0; N 1st St crosses it at -100.0, and S 1st St carries on
# south from there (the same road); Oak St ends on Main St at -99.99; I- 20 runs east-west along 32.05.
MAP = {
    "bbox": [-100.1, 31.9, -99.9, 32.1],
    "roads": [{"name": "I- 20", "primary": True, "lines": [[[-100.1, 32.05], [-99.9, 32.05]]]}],
    "names": ["Main St", "N 1st St", "S 1st St", "Oak St"],
    "streets": [[[-100.05, 32.0], [-99.95, 32.0]],
                [[-100.0, 32.0], [-100.0, 32.02]],
                [[-100.0, 31.98], [-100.0, 32.0]],
                [[-99.99, 32.0001], [-99.99, 32.03]],
                [[-99.98, 31.99], [-99.98, 31.995]]],  # no name
    "street_names": [0, 1, 2, 3, -1],
}


class StreetFinderTest(unittest.TestCase):
    def setUp(self):
        self.finder = StreetFinder(MAP)

    def test_at_an_intersection(self):
        self.assertEqual(self.finder.near(32.0003, -100.0003), "N 1st St & Main St")
        self.assertEqual(self.finder.near(32.0005, -99.9901), "Oak St & Main St")  # Oak St ends on Main St

    def test_along_a_road(self):
        self.assertEqual(self.finder.near(32.0, -99.96), "Main St, 1.8 mi E of Oak St")
        self.assertEqual(self.finder.near(32.01, -100.0), "N 1st St, 0.7 mi N of Main St")

    def test_off_the_road(self):
        self.assertEqual(self.finder.near(32.01, -99.993), "0.7 mi N of Oak St & Main St")

    def test_a_road_with_no_crossing(self):
        self.assertEqual(self.finder.near(32.05, -99.95), "I-20")

    def test_nowhere_near_a_road(self):
        self.assertEqual(self.finder.near(33.0, -100.0), "")

    def test_a_road_is_not_its_own_crossing(self):
        self.assertEqual(self.finder.near(31.99, -100.0), "S 1st St, 0.7 mi S of Main St")

    def test_words(self):
        self.assertEqual(road_name("I- 20"), "I-20")
        self.assertEqual(same_road("N Ave B"), "Ave B")
        self.assertEqual(same_road("Loop 322 E"), "Loop 322")
        self.assertEqual(same_road("N"), "N")
        self.assertEqual(distance_text(30), "100 ft")
        self.assertEqual(distance_text(5), "50 ft")
        self.assertEqual(distance_text(1609.344 * 2.04), "2.0 mi")


if __name__ == "__main__":
    unittest.main()
