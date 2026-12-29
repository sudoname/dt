from slow_vrp import sizing, observe
import unittest


class Slow(unittest.TestCase):
    def test_whole_contract(self):
        s = sizing(1)
        self.assertEqual(s["reserved"], 404)
        self.assertEqual(s["minimum_nav"], {1:40400, 2:20200})
        self.assertFalse(any(s["eligible"].values()))
        self.assertEqual(sizing(1,20200)["eligible"], {1:False, 2:True})

    def test_trigger_order_and_gaps(self):
        self.assertTrue(observe(1,None,21)["gap"])
        self.assertEqual(observe(1,.5,21)["net"],46)
        self.assertEqual(observe(1,2,21)["reason"],"loss")
        self.assertEqual(observe(1,1,21)["reason"],"time")
        self.assertEqual(observe(1,5,0)["net"],-402)
        self.assertTrue(observe(1,5.2,22)["exceeds_reserve"])
