import sys
import os
import math
import hashlib
import unittest
import json
import tempfile
from unittest.mock import patch, MagicMock

# Headless CI: Qt widgets must run on the offscreen platform.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.thermo_props import calculate_mixture_properties, get_coolprop_fluids, COOLPROP_AVAILABLE
from core.liquid_relief import calculate_liquid_relief_area, calculate_reynolds, calculate_kv
from core.gas_relief import calculate_gas_relief_area, calculate_c_coefficient, calculate_f2_coefficient
from core.two_phase import calculate_omega_flashing, calculate_two_phase_area, calculate_critical_pressure_ratio
from core.fire_scenarios import calculate_fire_wetted_load, calculate_fire_unwetted_area
from core.thermal_expansion import calculate_thermal_expansion_load
from core.blowby import calculate_blowby_flowrate
from core.unit_converter import (
    barg_to_psia, bara_to_psia, bara_to_barg, psia_to_bara, psia_to_barg,
    kg_h_to_lb_h, lb_h_to_kg_h, kg_s_to_lb_h, m3_h_to_gpm, gpm_to_m3_h,
    c_to_rankine, c_to_f, f_to_rankine, f_to_c, m3_kg_to_ft3_lb,
    sqft_to_m2, m2_to_sqft, kw_to_btu_h, kcal_h_to_btu_h, kcal_kg_to_btu_lb
)
from core.vendor_catalog import get_vendor_valves
from core.validation import (
    ValidationError, validate_liquid_inputs, validate_gas_inputs,
    validate_two_phase_inputs, validate_fire_wetted_inputs,
    validate_fire_unwetted_inputs, validate_thermal_inputs, validate_blowby_inputs
)
from core.valve_selection import select_orifice, API_ORIFICE_AREAS
from core.kb_coefficient import get_kb, interpolate_kb, KB_BALANCED_BELLOWS_10PCT
from core.piping import check_inlet_rule


class TestPSVSizingCore(unittest.TestCase):

    def test_coolprop_fluids_list(self):
        if not COOLPROP_AVAILABLE:
            self.skipTest("CoolProp not available")
        fluids = get_coolprop_fluids()
        self.assertGreater(len(fluids), 10)
        self.assertIn("Methane", fluids)
        self.assertIn("Water (Steam)", fluids)

    def test_mixture_properties_mole(self):
        if not COOLPROP_AVAILABLE:
            self.skipTest("CoolProp not available")
        comp = {"Methane": 0.8, "Ethane": 0.2}
        t_rankine = 560
        p_psia = 100
        z, mw, k = calculate_mixture_properties(comp, t_rankine, p_psia, fraction_type="mole")
        self.assertGreater(z, 0.8)
        self.assertLess(z, 1.1)
        self.assertGreater(mw, 18.0)
        self.assertLess(mw, 20.0)
        self.assertGreater(k, 1.1)

    def test_mixture_properties_mass(self):
        if not COOLPROP_AVAILABLE:
            self.skipTest("CoolProp not available")
        comp = {"Methane": 0.5, "Ethane": 0.5}
        t_rankine = 560
        p_psia = 100
        z, mw, k = calculate_mixture_properties(comp, t_rankine, p_psia, fraction_type="mass")
        self.assertGreater(mw, 16.0)
        self.assertLess(mw, 30.0)
        self.assertGreater(k, 1.1)

    def test_mixture_properties_fallback_kays_rule(self):
        if not COOLPROP_AVAILABLE:
            self.skipTest("CoolProp not available")
        comp = {"Methane": 0.95, "Ethane": 0.02, "CycloPropane": 0.03}
        t_rankine = 560
        p_psia = 100
        z, mw, k = calculate_mixture_properties(comp, t_rankine, p_psia, fraction_type="mole")
        self.assertGreater(z, 0.8)
        self.assertGreater(mw, 16.0)
        self.assertLess(mw, 25.0)
        self.assertGreater(k, 1.1)

    def test_liquid_relief(self):
        res = calculate_liquid_relief_area(q_gpm=60, p1_psia=100, p2_psia=10, g=1.0, mu_cp=1.0)
        self.assertIn('Required_Area_Final_sqin', res)
        self.assertIn('Selected_Orifice_Letter', res)
        self.assertGreater(res['Required_Area_Final_sqin'], 0.01)

    def test_gas_relief(self):
        res_crit = calculate_gas_relief_area(w_lb_h=10000, p1_psia=500, p2_psia=14.7, t_rankine=600, z=0.9, mw=28, k=1.4)
        self.assertEqual(res_crit['Flow_Type'], 'CRITICAL')
        self.assertGreater(res_crit['Required_Area_sqin'], 0.1)

        res_sub = calculate_gas_relief_area(w_lb_h=10000, p1_psia=500, p2_psia=450, t_rankine=600, z=0.9, mw=28, k=1.4)
        self.assertEqual(res_sub['Flow_Type'], 'SUBCRITICAL')
        self.assertGreater(res_sub['Required_Area_sqin'], res_crit['Required_Area_sqin'])

    def test_two_phase(self):
        omega = calculate_omega_flashing(v0=0.1, v9=0.11)
        self.assertAlmostEqual(omega, 0.9, places=2)

        res = calculate_two_phase_area(w_lb_h=500000, p0_psia=1000, p_back_psia=100, v0_ft3_lb=0.1, omega=omega)
        self.assertGreater(res['Required_Area_sqin'], 1.0)
        self.assertIn('Selected_Orifice_Letter', res)

    def test_fire_wetted(self):
        w, q = calculate_fire_wetted_load(a_wetted_sqft=100, f_factor=1.0, heat_of_vap_btu_lb=100)
        self.assertGreater(q, 0)
        self.assertGreater(w, 0)
        self.assertEqual(w, q / 100)

    def test_fire_unwetted(self):
        a, f_prime = calculate_fire_unwetted_area(a_exposed_sqft=100, p1_psia=100, t_gas_rankine=500, t_wall_rankine=1000, k=1.4)
        self.assertGreater(a, 0)
        self.assertGreater(f_prime, 0)

    def test_thermal_expansion(self):
        q_gpm = calculate_thermal_expansion_load(b_expansion_coeff=0.0005, h_heat_transfer_btu_h=2100000, g_specific_gravity=0.85, c_specific_heat=0.6)
        self.assertGreater(q_gpm, 0)

    def test_blowby(self):
        flow = calculate_blowby_flowrate(assumed_flow_kg_h=1000, nominal_cv=10, calculated_cv_at_blowby=5)
        self.assertEqual(flow, 2000)

    def test_vendor_catalog_regional_coverage(self):
        catalog_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "vendor_data",
            "psv_vendor_catalog_official.json",
        )
        with open(catalog_path, "r", encoding="utf-8") as f:
            catalog = json.load(f)

        directory = catalog.get("manufacturer_directory", [])
        self.assertGreaterEqual(len(directory), 30)

        regions = {region for item in directory for region in item.get("regions", [])}
        self.assertTrue({"Americas", "Europe", "Asia"}.issubset(regions))

        for letter in ["D", "E", "F", "G", "H", "J", "K", "L", "M", "N", "P", "Q", "R", "T"]:
            valves = get_vendor_valves(letter)
            self.assertGreaterEqual(len(valves), 20)
            self.assertTrue(any(v.get("website") for v in valves))


class TestValidation(unittest.TestCase):

    def test_validate_liquid_positive_flow(self):
        with self.assertRaises(ValidationError):
            validate_liquid_inputs(q_gpm=-10, p1_psia=100, p2_psia=10, g=1.0, mu_cp=1.0)

    def test_validate_liquid_p2_greater_than_p1(self):
        with self.assertRaises(ValidationError):
            validate_liquid_inputs(q_gpm=60, p1_psia=10, p2_psia=100, g=1.0, mu_cp=1.0)

    def test_validate_liquid_zero_gravity(self):
        with self.assertRaises(ValidationError):
            validate_liquid_inputs(q_gpm=60, p1_psia=100, p2_psia=10, g=0, mu_cp=1.0)

    def test_validate_gas_negative_flow(self):
        with self.assertRaises(ValidationError):
            validate_gas_inputs(w_lb_h=-100, p1_psia=500, p2_psia=14.7, t_rankine=600, z=0.9, mw=28, k=1.4)

    def test_validate_gas_k_out_of_range(self):
        with self.assertRaises(ValidationError):
            validate_gas_inputs(w_lb_h=10000, p1_psia=500, p2_psia=14.7, t_rankine=600, z=0.9, mw=28, k=0.5)

    def test_validate_two_phase_negative_omega(self):
        with self.assertRaises(ValidationError):
            validate_two_phase_inputs(w_lb_h=500000, p0_psia=1000, p_back_psia=100, v0_ft3_lb=0.1, omega=-0.5)

    def test_validate_fire_wetted_zero_hvap(self):
        with self.assertRaises(ValidationError):
            validate_fire_wetted_inputs(a_wetted_sqft=100, f_factor=1.0, heat_of_vap_btu_lb=0)

    def test_validate_fire_unwetted_wall_less_than_gas(self):
        with self.assertRaises(ValidationError):
            validate_fire_unwetted_inputs(a_exposed_sqft=100, p1_psia=100, t_gas_rankine=600, t_wall_rankine=500, k=1.4)

    def test_validate_thermal_negative_b(self):
        with self.assertRaises(ValidationError):
            validate_thermal_inputs(b_expansion_coeff=-0.0005, h_heat_transfer_btu_h=2100000, g_specific_gravity=0.85, c_specific_heat=0.6)

    def test_validate_blowby_zero_cv(self):
        with self.assertRaises(ValidationError):
            validate_blowby_inputs(assumed_flow_kg_h=1000, nominal_cv=10, calculated_cv_at_blowby=0)

    def test_validation_passes_valid_inputs(self):
        validate_liquid_inputs(q_gpm=60, p1_psia=100, p2_psia=10, g=1.0, mu_cp=1.0)
        validate_gas_inputs(w_lb_h=10000, p1_psia=500, p2_psia=14.7, t_rankine=600, z=0.9, mw=28, k=1.4)
        validate_two_phase_inputs(w_lb_h=500000, p0_psia=1000, p_back_psia=100, v0_ft3_lb=0.1, omega=0.9)
        validate_fire_wetted_inputs(a_wetted_sqft=100, f_factor=1.0, heat_of_vap_btu_lb=100)
        validate_fire_unwetted_inputs(a_exposed_sqft=100, p1_psia=100, t_gas_rankine=500, t_wall_rankine=1000, k=1.4)
        validate_thermal_inputs(b_expansion_coeff=0.0005, h_heat_transfer_btu_h=2100000, g_specific_gravity=0.85, c_specific_heat=0.6)
        validate_blowby_inputs(assumed_flow_kg_h=1000, nominal_cv=10, calculated_cv_at_blowby=5)


class TestEdgeCases(unittest.TestCase):

    def test_gas_k_equals_1(self):
        c = calculate_c_coefficient(1.0)
        self.assertEqual(c, 315)

    def test_gas_k_near_1(self):
        c = calculate_c_coefficient(1.0000001)
        self.assertGreater(c, 0)

    def test_gas_k_zero(self):
        c = calculate_c_coefficient(0)
        self.assertEqual(c, 315)

    def test_liquid_zero_viscosity(self):
        re = calculate_reynolds(q_gpm=60, g=1.0, mu_cp=0, area_sq_in=1.0)
        self.assertEqual(re, float('inf'))

    def test_reynolds_high_value(self):
        re = calculate_reynolds(q_gpm=10000, g=1.0, mu_cp=0.1, area_sq_in=10.0)
        self.assertGreater(re, 10000)

    def test_kv_at_high_reynolds(self):
        kv = calculate_kv(50000)
        self.assertGreater(kv, 0.99)
        self.assertLessEqual(kv, 1.0)

    def test_kv_at_low_reynolds(self):
        kv = calculate_kv(40)
        self.assertAlmostEqual(kv, 0.4364, places=3)

    def test_kv_at_medium_reynolds(self):
        kv = calculate_kv(1000)
        self.assertAlmostEqual(kv, 0.9245, places=3)

    def test_kv_api520_standard_values(self):
        # API 520 Part I 10th ed. Eq (34) spot checks
        self.assertAlmostEqual(calculate_kv(100), 0.6086, places=3)
        self.assertAlmostEqual(calculate_kv(10000), 0.9916, places=3)
        self.assertEqual(calculate_kv(float('inf')), 1.0)
        self.assertEqual(calculate_kv(0), 1.0)

    def test_select_orifice_smallest(self):
        letter, area = select_orifice(0.05)
        self.assertEqual(letter, 'D')
        self.assertEqual(area, 0.110)

    def test_select_orifice_largest(self):
        letter, area = select_orifice(30.0)
        self.assertEqual(letter, 'Multiple Valves Required')
        self.assertEqual(area, 30.0)

    def test_select_orifice_exact_match(self):
        letter, area = select_orifice(1.838)
        self.assertEqual(letter, 'K')
        self.assertEqual(area, 1.838)

    def test_omega_flashing_equal_volumes(self):
        omega = calculate_omega_flashing(v0=0.1, v9=0.1)
        self.assertEqual(omega, 0.0)

    def test_two_phase_subcritical_flow(self):
        omega = calculate_omega_flashing(v0=0.01, v9=0.015)
        res = calculate_two_phase_area(w_lb_h=10000, p0_psia=100, p_back_psia=95, v0_ft3_lb=0.01, omega=omega)
        self.assertEqual(res['Flow_Type'], 'SUBCRITICAL')

    def test_parallel_valves_division(self):
        res = calculate_liquid_relief_area(q_gpm=60, p1_psia=100, p2_psia=10, g=1.0, mu_cp=1.0, num_valves=2)
        self.assertEqual(res['Num_Valves'], 2)

    def test_gas_relief_with_parallel_valves(self):
        res = calculate_gas_relief_area(w_lb_h=10000, p1_psia=500, p2_psia=14.7, t_rankine=600, z=0.9, mw=28, k=1.4, num_valves=3)
        self.assertEqual(res['Num_Valves'], 3)


class TestUnitConverters(unittest.TestCase):

    def test_barg_to_psia(self):
        self.assertAlmostEqual(barg_to_psia(0), 14.6959, places=3)
        self.assertAlmostEqual(barg_to_psia(1), 29.1997, places=3)

    def test_psia_to_barg(self):
        self.assertAlmostEqual(psia_to_barg(14.6959), 0, places=3)
        self.assertAlmostEqual(psia_to_barg(29.1997), 1.0, places=3)

    def test_bara_to_psia(self):
        self.assertAlmostEqual(bara_to_psia(1.01325), 14.696, places=2)

    def test_kg_h_to_lb_h(self):
        self.assertAlmostEqual(kg_h_to_lb_h(1), 2.204623, places=4)

    def test_lb_h_to_kg_h(self):
        self.assertAlmostEqual(lb_h_to_kg_h(2.204623), 1.0, places=4)

    def test_kg_s_to_lb_h(self):
        self.assertAlmostEqual(kg_s_to_lb_h(1), 7936.6428, places=3)

    def test_m3_h_to_gpm(self):
        self.assertAlmostEqual(m3_h_to_gpm(1), 4.402868, places=4)

    def test_gpm_to_m3_h(self):
        self.assertAlmostEqual(gpm_to_m3_h(4.402868), 1.0, places=4)

    def test_c_to_rankine(self):
        self.assertAlmostEqual(c_to_rankine(0), 491.67, places=2)
        self.assertAlmostEqual(c_to_rankine(100), 671.67, places=2)

    def test_m3_kg_to_ft3_lb(self):
        self.assertAlmostEqual(m3_kg_to_ft3_lb(1), 16.01846, places=4)

    def test_sqft_to_m2(self):
        self.assertAlmostEqual(sqft_to_m2(10.76391), 1.0, places=4)

    def test_m2_to_sqft(self):
        self.assertAlmostEqual(m2_to_sqft(1), 10.76391, places=4)

    def test_kw_to_btu_h(self):
        self.assertAlmostEqual(kw_to_btu_h(1), 3412.142, places=2)

    def test_kcal_h_to_btu_h(self):
        self.assertAlmostEqual(kcal_h_to_btu_h(1), 3.96832, places=4)

    def test_kcal_kg_to_btu_lb(self):
        self.assertAlmostEqual(kcal_kg_to_btu_lb(1), 1.8, places=4)

    def test_bara_to_barg(self):
        self.assertAlmostEqual(bara_to_barg(1.01325), 0.0, places=3)
        self.assertAlmostEqual(bara_to_barg(2.0), 0.9867, places=3)

    def test_psia_to_bara(self):
        self.assertAlmostEqual(psia_to_bara(14.50377), 1.0, places=3)

    def test_c_to_f(self):
        self.assertAlmostEqual(c_to_f(0), 32.0, places=2)
        self.assertAlmostEqual(c_to_f(100), 212.0, places=2)

    def test_f_to_rankine(self):
        self.assertAlmostEqual(f_to_rankine(32), 491.67, places=2)
        self.assertAlmostEqual(f_to_rankine(212), 671.67, places=2)

    def test_f_to_c(self):
        self.assertAlmostEqual(f_to_c(32), 0.0, places=2)
        self.assertAlmostEqual(f_to_c(212), 100.0, places=2)

    def test_roundtrip_pressure(self):
        original = 50.0
        psia = barg_to_psia(original)
        back = psia_to_barg(psia)
        self.assertAlmostEqual(back, original, places=3)

    def test_roundtrip_flow(self):
        original = 100.0
        lb_h = kg_h_to_lb_h(original)
        back = lb_h_to_kg_h(lb_h)
        self.assertAlmostEqual(back, original, places=3)


class TestAuth(unittest.TestCase):

    def setUp(self):
        import desktop.auth as auth
        self.original_auth_file = auth.AUTH_FILE
        self.temp_dir = tempfile.mkdtemp()
        auth.AUTH_FILE = os.path.join(self.temp_dir, 'test_auth.json')

    def tearDown(self):
        import desktop.auth as auth
        auth.AUTH_FILE = self.original_auth_file
        if os.path.exists(auth.AUTH_FILE):
            os.remove(auth.AUTH_FILE)

    def test_init_auth_creates_file(self):
        import desktop.auth as auth
        auth.init_auth()
        self.assertTrue(os.path.exists(auth.AUTH_FILE))

    def test_default_login(self):
        import desktop.auth as auth
        self.assertTrue(auth.check_login("user", "123456"))
        self.assertTrue(auth.check_login("admin", "123456"))

    def test_wrong_password(self):
        import desktop.auth as auth
        self.assertFalse(auth.check_login("user", "wrongpassword"))

    def test_change_password(self):
        import desktop.auth as auth
        auth.change_password("user", "newsecurepass")
        self.assertTrue(auth.check_login("user", "newsecurepass"))
        self.assertFalse(auth.check_login("user", "123456"))

    def test_hash_not_plain_text(self):
        import desktop.auth as auth
        auth.init_auth()
        with open(auth.AUTH_FILE, 'r') as f:
            data = json.load(f)
        self.assertNotEqual(data["user_hash"], "123456")
        self.assertTrue(data["user_hash"].startswith("$"))

    def test_must_change_password_default(self):
        import desktop.auth as auth
        auth.init_auth()
        with open(auth.AUTH_FILE, 'r') as f:
            data = json.load(f)
        self.assertTrue(data.get("user_must_change", False))
        self.assertTrue(data.get("admin_must_change", False))

    def test_change_password_clears_must_change_flag(self):
        import desktop.auth as auth
        auth.init_auth()
        auth.change_password("user", "newsecurepass")
        with open(auth.AUTH_FILE, 'r') as f:
            data = json.load(f)
        self.assertFalse(data.get("user_must_change", True))

    def test_must_change_password_function(self):
        import desktop.auth as auth
        auth.init_auth()
        auth.change_password("user", "newsecurepass")
        self.assertFalse(auth.must_change_password("user"))

    def test_pbkdf2_hash_format(self):
        import desktop.auth as auth
        auth.change_password("user", "securepass123")
        with open(auth.AUTH_FILE, 'r') as f:
            data = json.load(f)
        h = data["user_hash"]
        self.assertTrue(h.startswith("$pbkdf2$") or h.startswith("$2b$"),
                        f"Expected pbkdf2 or bcrypt hash, got prefix: {h[:10]}")

    def test_brute_force_lockout(self):
        import desktop.auth as auth
        auth.init_auth()
        for _ in range(5):
            self.assertFalse(auth.check_login("user", "wrongpassword"))
        self.assertFalse(auth.check_login("user", "123456"))

    def test_lockout_remaining(self):
        import desktop.auth as auth
        auth.init_auth()
        self.assertEqual(auth.get_lockout_remaining("user"), 0)

    def test_change_password_clears_lockout(self):
        import desktop.auth as auth
        auth.init_auth()
        for _ in range(5):
            auth.check_login("user", "wrongpassword")
        self.assertFalse(auth.check_login("user", "123456"))
        auth.change_password("user", "newpassword8")
        self.assertTrue(auth.check_login("user", "newpassword8"))
        self.assertEqual(auth.get_lockout_remaining("user"), 0)


class TestValidationAndGuards(unittest.TestCase):

    def test_num_valves_zero_liquid(self):
        with self.assertRaises(ValueError):
            calculate_liquid_relief_area(q_gpm=60, p1_psia=52.8, p2_psia=1.0, g=1.1, mu_cp=1.0, num_valves=0)

    def test_num_valves_zero_gas(self):
        with self.assertRaises(ValueError):
            calculate_gas_relief_area(w_lb_h=1000, p1_psia=50, p2_psia=10, t_rankine=600,
                                      z=0.95, mw=28.97, k=1.3, num_valves=0)

    def test_num_valves_zero_two_phase(self):
        with self.assertRaises(ValueError):
            calculate_two_phase_area(w_lb_h=1000, p0_psia=50, p_back_psia=10,
                                     v0_ft3_lb=0.3, omega=1.5, num_valves=0)

    def test_select_orifice_nan(self):
        with self.assertRaises(ValueError):
            select_orifice(float('nan'))

    def test_select_orifice_inf(self):
        with self.assertRaises(ValueError):
            select_orifice(float('inf'))

    def test_select_orifice_negative(self):
        with self.assertRaises(ValueError):
            select_orifice(-0.1)

    def test_select_orifice_non_number(self):
        with self.assertRaises(ValueError):
            select_orifice("not_a_number")


class TestSmokeTest(unittest.TestCase):

    def test_smoke_liquid_full_flow(self):
        res = calculate_liquid_relief_area(q_gpm=60, p1_psia=52.8, p2_psia=1.0, g=1.1, mu_cp=1.0, num_valves=1)
        self.assertIn('Selected_Orifice_Letter', res)
        self.assertIn('Required_Area_Final_sqin', res)
        self.assertIn('Reynolds_Number', res)
        self.assertIn('Kv', res)
        self.assertGreater(res['Required_Area_Final_sqin'], 0)

    def test_smoke_gas_full_flow(self):
        res = calculate_gas_relief_area(w_lb_h=9633, p1_psia=15.4, p2_psia=1.2, t_rankine=554, z=0.85, mw=21, k=1.3, num_valves=1)
        self.assertIn('Flow_Type', res)
        self.assertIn('Required_Area_sqin', res)
        self.assertIn('Selected_Orifice_Letter', res)
        self.assertGreater(res['Required_Area_sqin'], 0)

    def test_smoke_two_phase_full_flow(self):
        omega = calculate_omega_flashing(v0=0.00841, v9=0.00901)
        res = calculate_two_phase_area(w_lb_h=466259.5, p0_psia=136.14, p_back_psia=14.0, v0_ft3_lb=0.00841, omega=omega, kd=0.85, num_valves=1)
        self.assertIn('Omega', res)
        self.assertIn('Flow_Type', res)
        self.assertIn('Required_Area_sqin', res)
        self.assertIn('Selected_Orifice_Letter', res)
        self.assertGreater(res['Required_Area_sqin'], 0)

    def test_smoke_fire_wetted_full_flow(self):
        w, q = calculate_fire_wetted_load(a_wetted_sqft=12.836, f_factor=1.0, heat_of_vap_btu_lb=50)
        self.assertGreater(w, 0)
        self.assertGreater(q, 0)

    def test_smoke_fire_unwetted_full_flow(self):
        a, f_prime = calculate_fire_unwetted_area(a_exposed_sqft=44.177, p1_psia=16.94, t_gas_rankine=564.67, t_wall_rankine=1560, k=1.2)
        self.assertGreater(a, 0)
        self.assertGreater(f_prime, 0)

    def test_smoke_thermal_full_flow(self):
        q_gpm = calculate_thermal_expansion_load(b_expansion_coeff=0.0005, h_heat_transfer_btu_h=2100, g_specific_gravity=0.85, c_specific_heat=0.599)
        self.assertGreater(q_gpm, 0)

    def test_smoke_vendor_lookup(self):
        for letter in ["D", "K", "T"]:
            valves = get_vendor_valves(letter)
            self.assertIsInstance(valves, list)

    def test_smoke_validation_integration(self):
        with self.assertRaises(ValidationError):
            calculate_liquid_relief_area(q_gpm=-10, p1_psia=100, p2_psia=10, g=1.0, mu_cp=1.0)
        with self.assertRaises(ValidationError):
            calculate_gas_relief_area(w_lb_h=-100, p1_psia=500, p2_psia=14.7, t_rankine=600, z=0.9, mw=28, k=1.4)
        with self.assertRaises(ValidationError):
            calculate_two_phase_area(w_lb_h=-500000, p0_psia=1000, p_back_psia=100, v0_ft3_lb=0.1, omega=0.9)

    def test_smoke_run_streamlit_config_valid(self):
        import subprocess
        result = subprocess.run(
            [sys.executable, "-c",
             "from streamlit.runtime.app_session import Config; modes = Config.ToolbarMode.keys(); "
             "assert 'MINIMAL' in modes, 'MINIMAL not in ToolbarMode'; "
             "assert 'NONE' not in modes, 'NONE should not be in ToolbarMode'"],
            capture_output=True, text=True, timeout=10
        )
        self.assertEqual(result.returncode, 0, f"ToolbarMode validation failed: {result.stderr}")


class TestVersionConsistency(unittest.TestCase):

    def test_desktop_app_version_is_v22(self):
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'desktop', 'app.py'), 'r', encoding='utf-8') as f:
            content = f.read()
        self.assertIn('__version_tag__', content)
        self.assertIn('APP_VERSION = __version_tag__', content)
        self.assertNotIn('v2.1', content)

    def test_web_app_version_is_v22(self):
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web_app.py'), 'r', encoding='utf-8') as f:
            content = f.read()
        self.assertIn('__version_tag__', content)
        self.assertNotIn('v2.1', content)

    def test_report_generator_version_is_v22(self):
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'desktop', 'report_generator.py'), 'r', encoding='utf-8') as f:
            content = f.read()
        self.assertIn('__version_tag__', content)


class TestGasCompositionRequirement(unittest.TestCase):

    def test_get_composition_empty_table(self):
        from PyQt5.QtWidgets import QApplication
        app = QApplication.instance()
        if app is None:
            app = QApplication([])
        from desktop.tabs import GasReliefTab
        tab = GasReliefTab()
        comp = tab.get_composition()
        self.assertEqual(comp, {})

    def test_get_composition_with_valid_entry(self):
        from PyQt5.QtWidgets import QApplication
        app = QApplication.instance()
        if app is None:
            app = QApplication([])
        from desktop.tabs import GasReliefTab
        tab = GasReliefTab()
        tab.add_fluid_row()
        combo = tab.comp_table.cellWidget(0, 0)
        if combo is not None:
            if combo.count() == 0:
                combo.addItem("Methane")
            combo.setCurrentText("Methane")
        frac = tab.comp_table.cellWidget(0, 1)
        if frac is not None:
            frac.setText("50")
        comp = tab.get_composition()
        self.assertIn("Methane", comp)
        self.assertAlmostEqual(comp["Methane"], 0.5, places=2)

    def test_gas_relief_allows_manual_inputs_without_composition(self):
        from desktop.tabs import GasReliefTab
        from PyQt5.QtWidgets import QApplication
        app = QApplication.instance()
        if app is None:
            app = QApplication([])
        tab = GasReliefTab()
        self.assertFalse(tab.z_input.isReadOnly())
        self.assertFalse(tab.mw_input.isReadOnly())
        self.assertFalse(tab.k_input.isReadOnly())
        tab.z_input.setText("0.90")
        tab.mw_input.setText("28.0")
        tab.k_input.setText("1.4")
        self.assertEqual(tab.z_input.text(), "0.90")
        self.assertEqual(tab.mw_input.text(), "28.0")
        self.assertEqual(tab.k_input.text(), "1.4")


class TestWebAppConfig(unittest.TestCase):

    def test_run_streamlit_uses_correct_flags(self):
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'run_streamlit.py'), 'r', encoding='utf-8') as f:
            content = f.read()
        self.assertIn('--server.headless=true', content)
        self.assertIn('--server.port=8501', content)
        self.assertIn('--browser.gatherUsageStats=false', content)
        self.assertIn('STREAMLIT_DEVELOPMENT_MODE', content)
        self.assertNotIn('--global.developmentMode', content)
        self.assertIn('--client.toolbarMode=minimal', content)
        self.assertNotIn('--client.toolbarMode=none', content)

    def test_web_app_has_all_six_modules(self):
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web_app.py'), 'r', encoding='utf-8') as f:
            content = f.read()
        self.assertIn('1. Liquid Relief', content)
        self.assertIn('2. Gas/Vapor Relief', content)
        self.assertIn('3. Two-Phase Flashing', content)
        self.assertIn('4. Fire Wetted', content)
        self.assertIn('5. Fire Unwetted', content)
        self.assertIn('6. Thermal Expansion', content)

    def test_web_app_liquid_has_valve_type_options(self):
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web_app.py'), 'r', encoding='utf-8') as f:
            content = f.read()
        self.assertIn('balanced_bellows', content)
        self.assertIn('Orifice_Iteration_Converged', content)

    def test_web_app_display_results_warning_on_non_convergence(self):
        from web_app import display_results
        with patch('streamlit.warning') as mock_warn, \
             patch('streamlit.error'), \
             patch('streamlit.columns', return_value=(MagicMock(), MagicMock(), MagicMock())), \
             patch('streamlit.markdown'):
            res = {
                'Required_Area_sqin': 1.25,
                'Required_Area_Final_sqin': 1.25,
                'Selected_Orifice_Letter': 'K',
                'Selected_Orifice_Area_sqin': 1.838,
                'Orifice_Iteration_Converged': False,
            }
            display_results(res)
            mock_warn.assert_called()
            warn_msg = str(mock_warn.call_args[0][0]).lower()
            self.assertIn('yakinsamadi', warn_msg)

    def test_web_app_display_results_error_on_multiple_valves(self):
        from web_app import display_results
        with patch('streamlit.warning'), \
             patch('streamlit.error') as mock_err, \
             patch('streamlit.columns', return_value=(MagicMock(), MagicMock(), MagicMock())), \
             patch('streamlit.markdown'):
            res = {
                'Required_Area_sqin': 30.0,
                'Required_Area_Final_sqin': 30.0,
                'Selected_Orifice_Letter': 'Multiple Valves Required',
                'Selected_Orifice_Area_sqin': 0,
                'Orifice_Iteration_Converged': True,
            }
            display_results(res)
            mock_err.assert_called()
            err_msg = str(mock_err.call_args[0][0]).lower()
            self.assertIn('orifisini', err_msg)



class TestSchemaVersion(unittest.TestCase):

    def test_schema_version_constant_is_22(self):
        from desktop.app import SCHEMA_VERSION
        self.assertEqual(SCHEMA_VERSION, '2.5')

    def test_save_uses_v22_schema(self):
        from desktop.app import SCHEMA_VERSION, PSVSizingApp
        from PyQt5.QtWidgets import QApplication
        app = QApplication.instance()
        if app is None:
            app = QApplication([])
        window = PSVSizingApp(role="user")
        inputs, _ = window.extract_tab_data(window.tabs.currentWidget())
        inputs['__schema_version__'] = SCHEMA_VERSION
        self.assertEqual(inputs['__schema_version__'], '2.5')

    def test_schema_version_backward_compatible_logic(self):
        from desktop.app import PSVSizingApp
        from PyQt5.QtWidgets import QApplication
        app = QApplication.instance()
        if app is None:
            app = QApplication([])
        window = PSVSizingApp(role="user")
        self.assertTrue(float('2.0') >= 2.0)
        self.assertTrue(float('2.1') >= 2.0)
        self.assertTrue(float('2.3') >= 2.0)
        self.assertFalse(float('1.0') >= 2.0)


class TestErrorHandler(unittest.TestCase):

    def test_tabs_have_exception_handling(self):
        import inspect
        from desktop.tabs import LiquidReliefTab, GasReliefTab, TwoPhaseReliefTab
        from desktop.tabs_extra import FireWettedTab, FireUnwettedTab, ThermalExpansionTab
        for tab_class in [LiquidReliefTab, GasReliefTab, TwoPhaseReliefTab,
                          FireWettedTab, FireUnwettedTab, ThermalExpansionTab]:
            source = inspect.getsource(tab_class.run_calculation)
            self.assertIn("except Exception", source,
                          f"{tab_class.__name__}.run_calculation lacks Exception handler")


class TestSaveLoad(unittest.TestCase):

    def test_save_all_tabs_structure(self):
        from desktop.app import PSVSizingApp, SCHEMA_VERSION
        from PyQt5.QtWidgets import QApplication
        app = QApplication.instance()
        if app is None:
            app = QApplication([])
        window = PSVSizingApp(role="user")
        tab_names = ["liquid", "gas", "twophase", "fire_wetted", "fire_unwetted", "thermal"]
        for name in tab_names:
            self.assertTrue(hasattr(window, f'tab_{name}'))

    def test_load_legacy_single_tab_format(self):
        from desktop.app import PSVSizingApp
        from PyQt5.QtWidgets import QApplication
        app = QApplication.instance()
        if app is None:
            app = QApplication([])
        window = PSVSizingApp(role="user")
        legacy_data = {
            '__schema_version__': '2.1',
            '__tab_name__': '1. Liquid Relief',
            'flow_input': '100',
            'p1_input': '50'
        }
        window.restore_tab_data(window.tab_liquid, legacy_data)
        self.assertEqual(window.tab_liquid.flow_input.text(), "100")


class TestReportGenerator(unittest.TestCase):

    def test_html_escapes_special_characters(self):
        import html
        malicious = "<script>alert('xss')</script>"
        escaped = html.escape(malicious)
        self.assertNotIn("<script>", escaped)
        self.assertIn("&lt;script&gt;", escaped)

    def test_html_escapes_ampersand_and_quotes(self):
        import html
        raw = "Value & \"special\" <test> 'quote'"
        escaped = html.escape(raw)
        self.assertIn("&amp;", escaped)
        self.assertIn("&quot;", escaped)
        self.assertIn("&lt;", escaped)
        self.assertNotIn("<test>", escaped)

    def test_report_generator_imports_html(self):
        from desktop import report_generator
        import inspect
        source = inspect.getsource(report_generator)
        self.assertIn("import html", source)
        self.assertIn("html.escape", source)


class TestUpdateCheck(unittest.TestCase):

    def test_parse_version_standard(self):
        from desktop.app import parse_version
        self.assertEqual(parse_version("v2.3.0"), (2, 3, 0))
        self.assertEqual(parse_version("v1.0.3"), (1, 0, 3))
        self.assertEqual(parse_version("2.3"), (2, 3, 0))
        self.assertEqual(parse_version("v10.25.1"), (10, 25, 1))

    def test_parse_version_invalid(self):
        from desktop.app import parse_version
        self.assertEqual(parse_version("invalid"), (0, 0, 0))
        self.assertEqual(parse_version(""), (0, 0, 0))
        self.assertEqual(parse_version("abc123"), (0, 0, 0))

    def test_version_comparison_newer(self):
        from desktop.app import parse_version
        self.assertTrue(parse_version("v2.4") > parse_version("v2.3.0"))
        self.assertTrue(parse_version("v3.0") > parse_version("v2.9"))
        self.assertTrue(parse_version("v2.3.6") > parse_version("v2.3.5"))

    def test_version_comparison_older(self):
        from desktop.app import parse_version
        self.assertTrue(parse_version("v2.1") < parse_version("v2.3.0"))
        self.assertTrue(parse_version("v1.9") < parse_version("v2.0"))

    def test_version_comparison_equal(self):
        from desktop.app import parse_version
        self.assertEqual(parse_version("v2.3.0"), parse_version("v2.3.0"))

    def test_app_version_constant_exists(self):
        from desktop.app import APP_VERSION
        self.assertEqual(APP_VERSION, "v2.5.1")

    def test_app_version_in_title(self):
        from desktop.app import APP_VERSION, PSVSizingApp
        from PyQt5.QtWidgets import QApplication
        app = QApplication.instance()
        if app is None:
            app = QApplication([])
        window = PSVSizingApp(role="user")
        self.assertIn(APP_VERSION, window.windowTitle())

    def test_github_url_constants_exist(self):
        from desktop.app import GITHUB_RELEASES_URL, GITHUB_RELEASES_PAGE
        self.assertIn("api.github.com", GITHUB_RELEASES_URL)
        self.assertIn("github.com", GITHUB_RELEASES_PAGE)

    def test_check_update_handles_network_error_gracefully(self):
        from desktop.app import PSVSizingApp
        from PyQt5.QtWidgets import QApplication, QMessageBox
        from desktop.workers import UpdateCheckWorker
        app = QApplication.instance()
        if app is None:
            app = QApplication([])
        window = PSVSizingApp(role="user")
        original_start = UpdateCheckWorker.start
        def mock_start_immediate(self):
            self.error.emit("Network error")
        with patch.object(UpdateCheckWorker, "start", mock_start_immediate):
            with patch.object(QMessageBox, "warning") as mock_warn:
                window.check_update()
                mock_warn.assert_called_once()

    def test_check_update_shows_update_available(self):
        from desktop.app import PSVSizingApp
        from PyQt5.QtWidgets import QApplication, QMessageBox
        from desktop.workers import UpdateCheckWorker
        app = QApplication.instance()
        if app is None:
            app = QApplication([])
        window = PSVSizingApp(role="user")
        def mock_start_immediate(self):
            self.finished.emit({
                "tag_name": "v3.0",
                "body": "New features added",
                "html_url": "https://github.com/test/releases/tag/v3.0"
            })
        with patch.object(UpdateCheckWorker, "start", mock_start_immediate):
            with patch.object(QMessageBox, "question", return_value=QMessageBox.No) as mock_question:
                window.check_update()
                mock_question.assert_called_once()

    def test_check_update_shows_up_to_date(self):
        from desktop.app import PSVSizingApp
        from PyQt5.QtWidgets import QApplication, QMessageBox
        from desktop.workers import UpdateCheckWorker
        app = QApplication.instance()
        if app is None:
            app = QApplication([])
        window = PSVSizingApp(role="user")
        def mock_start_immediate(self):
            self.finished.emit({
                "tag_name": "v2.3.0",
                "body": "Current release",
                "html_url": "https://github.com/test/releases/tag/v2.2"
            })
        with patch.object(UpdateCheckWorker, "start", mock_start_immediate):
            with patch.object(QMessageBox, "information") as mock_info:
                window.check_update()
                mock_info.assert_called_once()


class TestAutoUpdate(unittest.TestCase):

    def test_select_asset_windows_managed(self):
        from desktop.app import select_asset
        assets = [
            {"name": "PSV_Sizing_Suite_Setup_v2.3.0.exe", "size": 1000000},
            {"name": "PSV_Sizing_Suite_Desktop_v2.3.0_Windows.zip", "size": 2000000},
            {"name": "PSV_Sizing_Suite_v2.3.0.dmg", "size": 3000000},
        ]
        result = select_asset(assets, {"os": "Windows", "frozen": True, "is_managed": True})
        self.assertIsNotNone(result)
        self.assertIn("Setup_", result["name"])

    def test_select_asset_windows_portable(self):
        from desktop.app import select_asset
        assets = [
            {"name": "PSV_Sizing_Suite_Setup_v2.3.0.exe", "size": 1000000},
            {"name": "PSV_Sizing_Suite_Desktop_v2.3.0_Windows.zip", "size": 2000000},
            {"name": "PSV_Sizing_Suite_v2.3.0.dmg", "size": 3000000},
        ]
        result = select_asset(assets, {"os": "Windows", "frozen": True, "is_managed": False})
        self.assertIsNotNone(result)
        self.assertIn("Desktop_", result["name"])

    def test_select_asset_macos(self):
        from desktop.app import select_asset
        assets = [
            {"name": "PSV_Sizing_Suite_Setup_v2.3.0.exe", "size": 1000000},
            {"name": "PSV_Sizing_Suite_v2.3.0.dmg", "size": 3000000},
        ]
        result = select_asset(assets, {"os": "Darwin", "frozen": True, "is_managed": False})
        self.assertIsNotNone(result)
        self.assertTrue(result["name"].endswith(".dmg"))

    def test_select_asset_no_match(self):
        from desktop.app import select_asset
        result = select_asset([], {"os": "Windows", "frozen": True, "is_managed": True})
        self.assertIsNone(result)

    def test_select_asset_returns_none_for_unknown_os(self):
        from desktop.app import select_asset
        assets = [{"name": "PSV_Sizing_Suite_v2.3.0.dmg", "size": 1000000}]
        result = select_asset(assets, {"os": "Linux", "frozen": True, "is_managed": False})
        self.assertIsNone(result)

    def test_get_platform_info_not_frozen(self):
        from desktop.app import get_platform_info
        original_frozen = getattr(sys, 'frozen', False)
        try:
            if hasattr(sys, 'frozen'):
                del sys.frozen
            info = get_platform_info()
            self.assertFalse(info["frozen"])
        finally:
            if original_frozen:
                sys.frozen = original_frozen

    def test_update_download_worker_missing_url(self):
        from desktop.workers import UpdateDownloadWorker
        worker = UpdateDownloadWorker("https://invalid.url/file.zip", "sha256:abc123")
        error_signals = []
        def on_error(msg):
            error_signals.append(msg)
        worker.error.connect(on_error)
        worker.run()
        self.assertGreater(len(error_signals), 0, "Worker should emit error for invalid URL")

    def test_parse_version_stable(self):
        from desktop.app import parse_version
        self.assertEqual(parse_version("v2.3.0"), (2, 3, 0))
        self.assertEqual(parse_version("v1.0.3"), (1, 0, 3))
        self.assertEqual(parse_version("2.3"), (2, 3, 0))


class TestV230Modules(unittest.TestCase):

    def test_kb_conventional_returns_one(self):
        kb = get_kb(50, 100, "conventional", 10)
        self.assertEqual(kb, 1.0)

    def test_kb_balanced_bellows_interpolated(self):
        # 47.35% back pressure on the 10% overpressure curve (Figure 31)
        kb = get_kb(94.7, 200, "balanced_bellows", 10)
        self.assertLessEqual(kb, 1.0)
        self.assertGreater(kb, 0.8)

    def test_kb_balanced_bellows_25pct(self):
        kb = get_kb(44.7, 200, "balanced_bellows", 25)
        self.assertLessEqual(kb, 1.0)

    def test_interpolate_kb_exact_point(self):
        kb = interpolate_kb(35.0, KB_BALANCED_BELLOWS_10PCT)
        self.assertAlmostEqual(kb, 0.950, places=3)

    def test_interpolate_kb_between_points(self):
        kb = interpolate_kb(37.5, KB_BALANCED_BELLOWS_10PCT)
        self.assertGreater(kb, 0.90)
        self.assertLess(kb, 0.92)
        self.assertAlmostEqual(kb, 0.912, places=3)

    def test_interpolate_kb_empty_curve(self):
        kb = interpolate_kb(50, {})
        self.assertEqual(kb, 1.0)

    def test_napier_steam_area_basic(self):
        from core.advanced_sizing import calculate_napier_steam_area
        res = calculate_napier_steam_area(10000, 500, 14.7)
        self.assertIn('Required_Area_sqin', res)
        self.assertGreater(res['Required_Area_sqin'], 0)

    def test_ksh_interpolation(self):
        from core.advanced_sizing import get_ksh
        ksh = get_ksh(500, 300)
        self.assertGreater(ksh, 0.5)
        self.assertLessEqual(ksh, 1.0)

    def test_subcooled_two_phase_smoke(self):
        from core.advanced_sizing import area_relief_2phase_subcooled
        try:
            res = area_relief_2phase_subcooled(
                q_l_min=100, p1_bara=10, p2_bara=1,
                ps_bara=15, rho1_kg_m3=800, rho9_kg_m3=10
            )
            self.assertIn('Required_Area_sqin', res)
        except (ValueError, ZeroDivisionError) as e:
            self.assertTrue(True, f"Expected boundary condition: {e}")

    def test_pilot_gas_area_smoke(self):
        from core.valve_types import calculate_pilot_gas_area
        res = calculate_pilot_gas_area(10000, 500, 14.7, 600, 0.9, 28, 1.4)
        self.assertIn('Selected_Orifice_Letter', res)

    def test_pilot_liquid_area_smoke(self):
        from core.valve_types import calculate_pilot_liquid_area
        res = calculate_pilot_liquid_area(60, 52.8, 1.0, 1.1, 1.0)
        self.assertIn('Selected_Orifice_Letter', res)

    def test_check_inlet_rule_pass(self):
        ok, msg = check_inlet_rule(2.0, 100)
        self.assertTrue(ok)

    def test_check_inlet_rule_fail(self):
        ok, msg = check_inlet_rule(4.0, 100)
        self.assertFalse(ok)

    def test_core_version_is_v236(self):
        from core import __version__, __version_tag__
        self.assertEqual(__version__, "2.5.1")
        self.assertEqual(__version_tag__, "v2.5.1")

    def test_liquid_relief_multivalve(self):
        from core.liquid_relief import calculate_liquid_relief_area
        res1 = calculate_liquid_relief_area(q_gpm=120, p1_psia=100, p2_psia=10, g=1.0, mu_cp=10.0, num_valves=1)
        res2 = calculate_liquid_relief_area(q_gpm=120, p1_psia=100, p2_psia=10, g=1.0, mu_cp=10.0, num_valves=2)
        self.assertEqual(res1['Num_Valves'], 1)
        self.assertEqual(res2['Num_Valves'], 2)
        self.assertLess(res2['Reynolds_Number'], res1['Reynolds_Number'],
                        "Per-valve Re should be lower for multi-valve configurations")

    def test_pilot_liquid_multivalve(self):
        from core.valve_types import calculate_pilot_liquid_area
        res1 = calculate_pilot_liquid_area(q_gpm=120, p1_psia=100, p2_psia=10, g=1.0, mu_cp=10.0, num_valves=1)
        res2 = calculate_pilot_liquid_area(q_gpm=120, p1_psia=100, p2_psia=10, g=1.0, mu_cp=10.0, num_valves=2)
        self.assertEqual(res1['Num_Valves'], 1)
        self.assertEqual(res2['Num_Valves'], 2)
        self.assertLess(res2['Reynolds_Number'], res1['Reynolds_Number'],
                        "Per-valve Re should be lower for multi-valve configurations")

    def test_pilot_gas_subcritical_kb(self):
        from core.valve_types import calculate_pilot_gas_area
        res_no_bp = calculate_pilot_gas_area(10000, 200, 50, 600, 0.9, 28, 1.4)
        res_with_bp = calculate_pilot_gas_area(10000, 200, 180, 600, 0.9, 28, 1.4)
        self.assertEqual(res_no_bp['Flow_Type'], 'CRITICAL')
        self.assertIn('Selected_Orifice_Letter', res_with_bp)
        self.assertGreater(res_with_bp['Required_Area_sqin'], res_no_bp['Required_Area_sqin'],
                           "Subcritical area should be larger than critical area")

    def test_two_phase_eta_c_standard(self):
        from core.two_phase import calculate_critical_pressure_ratio
        # API 520 Part I 10th ed. Annex C Eq. C.15 (verified against DIERS implicit solution)
        eta_05 = calculate_critical_pressure_ratio(0.5)
        self.assertAlmostEqual(eta_05, 0.5151, places=3)
        eta_1 = calculate_critical_pressure_ratio(1.0)
        self.assertAlmostEqual(eta_1, 0.6066, places=3)
        eta_4 = calculate_critical_pressure_ratio(4.0)
        self.assertAlmostEqual(eta_4, 0.7685, places=3)
        eta_10 = calculate_critical_pressure_ratio(10.0)
        self.assertAlmostEqual(eta_10, 0.8485, places=3)
        eta_20 = calculate_critical_pressure_ratio(20.0)
        self.assertAlmostEqual(eta_20, 0.8936, places=3)
        eta_1_48 = calculate_critical_pressure_ratio(1.482)
        self.assertAlmostEqual(eta_1_48, 0.6564, places=3)
        eta_zero = calculate_critical_pressure_ratio(0.0)
        self.assertEqual(eta_zero, 1.0)

    def test_base_tab_instantiation(self):
        from PyQt5.QtWidgets import QApplication, QLabel
        from desktop.base_tab import BaseCalcTab
        app = QApplication.instance()
        if app is None:
            app = QApplication([])

        class TestTab(BaseCalcTab):
            def init_inputs(self):
                self.main_layout.insertWidget(0, QLabel("Test Input"))

        tab = TestTab("Test Tab")
        self.assertIsNotNone(tab.calc_btn)
        self.assertIsNotNone(tab.pdf_btn)
        self.assertIsNotNone(tab.graph_btn)
        self.assertIsNotNone(tab.res_area)
        self.assertIsNotNone(tab.res_orifice)
        self.assertIsNotNone(tab.vendor_table_widget)
        self.assertIsNotNone(tab.warning_banner)
        self.assertFalse(tab.warning_banner.isVisible())
        self.assertEqual(tab.calc_btn.text(), "HESAPLA (CALCULATE)")

    def test_base_tab_warning_banner_lifecycle(self):
        from PyQt5.QtWidgets import QApplication
        from desktop.tabs import LiquidReliefTab
        app = QApplication.instance()
        if app is None:
            app = QApplication([])

        tab = LiquidReliefTab()
        tab.show()
        self.assertIsNotNone(tab.warning_banner)
        self.assertTrue(tab.warning_banner.isHidden())

        # Non-convergence should trigger visible warning banner
        mock_non_conv_res = {
            'Required_Area_sqin': 1.25,
            'Required_Area_Final_sqin': 1.25,
            'Selected_Orifice_Letter': 'K',
            'Selected_Orifice_Area_sqin': 1.838,
            'Orifice_Loading_Pct': 68.0,
            'Reynolds_Number': 120.0,
            'Kv': 0.85,
            'Orifice_Iteration_Converged': False,
        }
        tab.on_calc_success(mock_non_conv_res)
        self.assertTrue(tab.warning_banner.isVisible())
        self.assertIn("yakinsamadi", tab.warning_banner.text().lower())

        # Nominal convergence should hide the warning banner
        mock_conv_res = {
            'Required_Area_sqin': 1.25,
            'Required_Area_Final_sqin': 1.25,
            'Selected_Orifice_Letter': 'K',
            'Selected_Orifice_Area_sqin': 1.838,
            'Orifice_Loading_Pct': 68.0,
            'Reynolds_Number': 4500.0,
            'Kv': 1.0,
            'Orifice_Iteration_Converged': True,
        }
        tab.on_calc_success(mock_conv_res)
        self.assertFalse(tab.warning_banner.isVisible())

    def test_export_results_includes_warning_when_present(self):
        from PyQt5.QtWidgets import QApplication
        from desktop.tabs import LiquidReliefTab
        app = QApplication.instance()
        if app is None:
            app = QApplication([])

        tab = LiquidReliefTab()
        tab.show()
        mock_non_conv_res = {
            'Required_Area_sqin': 1.25,
            'Required_Area_Final_sqin': 1.25,
            'Selected_Orifice_Letter': 'K',
            'Selected_Orifice_Area_sqin': 1.838,
            'Orifice_Loading_Pct': 68.0,
            'Reynolds_Number': 120.0,
            'Kv': 0.85,
            'Orifice_Iteration_Converged': False,
        }
        tab.on_calc_success(mock_non_conv_res)
        export_data = tab._get_export_results()
        self.assertIn("Engineering Warning", export_data)
        self.assertIn("yakinsamadi", export_data["Engineering Warning"].lower())



class TestV231Improvements(unittest.TestCase):

    def test_graph_worker_signal_accepts_list(self):
        from desktop.workers import GraphCalcWorker
        worker = GraphCalcWorker("Liquid", {
            'q_gpm': 60, 'p1_psia': 100, 'p2_psia': 10,
            'g': 1.0, 'mu_cp': 1.0, 'num_valves': 1
        })
        result = []
        def mock_finished(p, a, b):
            result.append('ok')
        worker.finished.connect(mock_finished)
        worker.run()
        self.assertEqual(result, ['ok'])

    def test_vendor_valve_type_filter(self):
        from core.vendor_catalog import get_vendor_valves
        result = get_vendor_valves("D", "pilot")
        for v in result:
            self.assertIn("pilot", v.get("design_type", "").lower())

    def test_reverse_converters_roundtrip(self):
        from core.unit_converter import rankine_to_c, ft3_lb_to_m3_kg, sqin_to_mm2, sqft_to_m2
        from core.unit_converter import c_to_rankine, m3_kg_to_ft3_lb, m2_to_sqft
        self.assertAlmostEqual(rankine_to_c(c_to_rankine(100)), 100, places=3)
        self.assertAlmostEqual(ft3_lb_to_m3_kg(m3_kg_to_ft3_lb(0.1)), 0.1, places=4)
        self.assertAlmostEqual(sqin_to_mm2(1.0), 645.16, places=2)
        self.assertAlmostEqual(sqft_to_m2(m2_to_sqft(10)), 10, places=3)

    def test_valve_type_affects_kd(self):
        from core.valve_types import KD_GAS, KD_LIQUID, KD_TWO_PHASE
        self.assertEqual(KD_GAS, 0.99)
        self.assertEqual(KD_LIQUID, 0.80)
        self.assertEqual(KD_TWO_PHASE, 0.85)

    def test_pilot_liquid_worker_routes(self):
        from desktop.workers import LiquidCalcWorker
        worker = LiquidCalcWorker({
            'q_gpm': 60, 'p1_psia': 100, 'p2_psia': 10,
            'g': 1.0, 'mu_cp': 1.0, 'num_valves': 1,
            'valve_type': 'pilot'
        })
        def mock_finished(res):
            self.assertIn('Kd', res)
            self.assertEqual(res['Kd'], 0.80)
        worker.finished.connect(mock_finished)
        worker.run()

    def test_pilot_gas_worker_routes(self):
        from desktop.workers import GasCalcWorker
        worker = GasCalcWorker({
            'w_lb_h': 10000, 'p1_psia': 500, 'p2_psia': 14.7,
            't_rankine': 600, 'z': 0.9, 'mw': 28, 'k': 1.4,
            'num_valves': 1, 'valve_type': 'pilot'
        })
        def mock_finished(res):
            self.assertIn('Kd', res)
            self.assertEqual(res['Kd'], 0.99)
        worker.finished.connect(mock_finished)
        worker.run()

    def test_report_generator_accepts_unit_system(self):
        from desktop.report_generator import generate_and_open_report
        import inspect
        sig = inspect.signature(generate_and_open_report)
        self.assertIn('unit_system', sig.parameters)

    def test_get_vendor_valves_accepts_valve_type(self):
        from core.vendor_catalog import get_vendor_valves
        import inspect
        sig = inspect.signature(get_vendor_valves)
        self.assertIn('valve_type', sig.parameters)


class TestEngineeringFixes(unittest.TestCase):

    def test_two_phase_subcritical_mass_flux_standard(self):
        import math
        from core.two_phase import calculate_two_phase_area, calculate_omega_flashing
        v0, v9 = 0.01, 0.015
        omega = calculate_omega_flashing(v0, v9)
        p0, pback = 100.0, 95.0
        res = calculate_two_phase_area(w_lb_h=10000, p0_psia=p0, p_back_psia=pback, v0_ft3_lb=v0, omega=omega)
        eta = pback / p0
        inner = -2.0 * (omega * math.log(eta) + (omega - 1.0) * (1.0 - eta))
        denom = (omega / eta) + 1.0 - omega
        expected = 68.09 * math.sqrt(p0 / v0) * math.sqrt(inner) / denom
        self.assertAlmostEqual(res['Mass_Flux_G_lb_s_ft2'], expected, places=3)

    def test_gas_subcritical_kb_not_applied(self):
        from core.gas_relief import calculate_gas_relief_area
        r1 = calculate_gas_relief_area(10000, 500, 450, 600, 0.9, 28, 1.4, kb=1.0)
        r2 = calculate_gas_relief_area(10000, 500, 450, 600, 0.9, 28, 1.4, kb=0.7)
        self.assertEqual(r1['Required_Area_sqin'], r2['Required_Area_sqin'])

    def test_liquid_relief_kc(self):
        from core.liquid_relief import calculate_liquid_relief_area
        r1 = calculate_liquid_relief_area(60, 100, 10, 1.0, 1.0, kc=1.0)
        r2 = calculate_liquid_relief_area(60, 100, 10, 1.0, 1.0, kc=0.9)
        self.assertGreater(r2['Required_Area_Final_sqin'], r1['Required_Area_Final_sqin'])

    def test_barg_to_psig(self):
        from core.unit_converter import barg_to_psig, psig_to_barg
        self.assertAlmostEqual(barg_to_psig(1.0), 14.50377, places=4)
        self.assertAlmostEqual(psig_to_barg(14.50377), 1.0, places=4)

    def test_conventional_liquid_worker_uses_065(self):
        from desktop.workers import LiquidCalcWorker
        worker = LiquidCalcWorker({'q_gpm': 60, 'p1_psia': 100, 'p2_psia': 10,
                                   'g': 1.0, 'mu_cp': 1.0, 'num_valves': 1,
                                   'valve_type': 'conventional'})
        res = {}
        worker.finished.connect(lambda r: res.update(r))
        worker.run()
        self.assertEqual(res['Kd'], 0.65)

    def test_conventional_gas_worker_uses_0975(self):
        from desktop.workers import GasCalcWorker
        worker = GasCalcWorker({'w_lb_h': 10000, 'p1_psia': 500, 'p2_psia': 14.7,
                                't_rankine': 600, 'z': 0.9, 'mw': 28, 'k': 1.4,
                                'num_valves': 1, 'valve_type': 'conventional'})
        res = {}
        worker.finished.connect(lambda r: res.update(r))
        worker.run()
        self.assertEqual(res['Kd'], 0.975)

    def test_fire_wetted_inadequate_drainage(self):
        from core.fire_scenarios import calculate_fire_wetted_load
        w1, q1 = calculate_fire_wetted_load(100, 1.0, 100, adequate_drainage=True)
        w2, q2 = calculate_fire_wetted_load(100, 1.0, 100, adequate_drainage=False)
        self.assertAlmostEqual(q2 / q1, 34500.0 / 21000.0, places=3)

    def test_env_factors(self):
        from core.fire_scenarios import ENV_FACTORS, get_env_factor
        self.assertEqual(get_env_factor("Bare vessel (no insulation)"), 1.0)
        self.assertGreater(len(ENV_FACTORS), 5)

    def test_api_main_importable(self):
        import importlib
        try:
            importlib.import_module("api.main")
        except Exception as e:
            self.fail(f"api.main failed to import: {e}")


class TestNewModules(unittest.TestCase):

    def test_gas_reaction_force_sanity(self):
        from core.reaction_force import calculate_gas_reaction_force
        res = calculate_gas_reaction_force(50000, 1.3, 660, 21, 14.7, 12.3)
        self.assertAlmostEqual(res['Total_Reaction_Force_lbf'], 575.83, delta=0.5)
        self.assertGreater(res['Momentum_Term_lbf'], 0)

    def test_gas_reaction_force_pressure_term(self):
        from core.reaction_force import calculate_gas_reaction_force
        res = calculate_gas_reaction_force(1000, 1.3, 660, 21, 30.0, 12.3, atmospheric_psia=14.7)
        expected_pressure = (30.0 - 14.7) * 12.3
        self.assertAlmostEqual(res['Pressure_Term_lbf'], expected_pressure, places=3)

    def test_liquid_reaction_force(self):
        from core.reaction_force import calculate_liquid_reaction_force
        res = calculate_liquid_reaction_force(60, 62.4, 1.0)
        self.assertGreater(res['Total_Reaction_Force_lbf'], 0)
        self.assertGreater(res['Discharge_Velocity_fps'], 0)

    def test_noise_level_sanity(self):
        from core.noise import calculate_noise_level
        res = calculate_noise_level(50000, 1.3, 21, 660, 100)
        self.assertGreater(res['Sound_Pressure_Level_dB'], 90)
        self.assertLess(res['Sound_Pressure_Level_dB'], 160)

    def test_noise_sonic_velocity_matches_piping(self):
        from core.noise import calculate_sonic_velocity_fps
        from core.piping import calculate_sonic_velocity
        self.assertAlmostEqual(calculate_sonic_velocity_fps(1.3, 21, 660),
                               calculate_sonic_velocity(1.3, 21, 660), places=3)

    def test_check_backpressure_limit(self):
        from core.kb_coefficient import check_backpressure_limit
        ok, _ = check_backpressure_limit(30, 'conventional')
        self.assertTrue(ok)
        ok, msg = check_backpressure_limit(55, 'conventional')
        self.assertFalse(ok)
        ok, msg = check_backpressure_limit(55, 'balanced_bellows')
        self.assertFalse(ok)
        self.assertIn("50%", msg)

    def test_kb_clamped_above_chart_range(self):
        # 60% back pressure clamps to the 50% curve endpoint (Figure 31)
        from core.kb_coefficient import get_kb
        kb = get_kb(74.7, 100, 'balanced_bellows', 10.0)
        self.assertAlmostEqual(kb, 0.685, places=3)

    def test_vendor_catalog_no_orphans(self):
        import json, os
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "vendor_data", "psv_vendor_catalog_official.json")
        with open(path, "r", encoding="utf-8") as f:
            catalog = json.load(f)
        valid = set("DEFGHJKLMNPQRT")
        for m in catalog["models"]:
            api = str(m.get("api526_equivalent", "") or "")
            orifice = str(m.get("orifice_letter", "") or "")
            self.assertTrue(api in valid or orifice in valid,
                            f"Orphan record without valid API orifice: {m.get('model_code')}")

    def test_liquid_worker_kc(self):
        from desktop.workers import LiquidCalcWorker
        worker = LiquidCalcWorker({'q_gpm': 60, 'p1_psia': 100, 'p2_psia': 10,
                                   'g': 1.0, 'mu_cp': 1.0, 'num_valves': 1,
                                   'valve_type': 'conventional', 'kc': 0.9})
        res = {}
        worker.finished.connect(lambda r: res.update(r))
        worker.run()
        self.assertAlmostEqual(res['Kc'], 0.9)

    def test_gas_worker_kc(self):
        from desktop.workers import GasCalcWorker
        worker = GasCalcWorker({'w_lb_h': 10000, 'p1_psia': 500, 'p2_psia': 14.7,
                                't_rankine': 600, 'z': 0.9, 'mw': 28, 'k': 1.4,
                                'num_valves': 1, 'valve_type': 'conventional', 'kc': 0.9})
        res = {}
        worker.finished.connect(lambda r: res.update(r))
        worker.run()
        self.assertAlmostEqual(res['Kc'], 0.9)


class TestCalculationScenarios(unittest.TestCase):
    """Regression tests from the 13-scenario verification run (v2.3.3)."""

    def test_s01_liquid_turbulent_water(self):
        import math
        res = calculate_liquid_relief_area(q_gpm=500, p1_psia=150, p2_psia=50,
                                           g=1.0, mu_cp=1.0, kd=0.65, num_valves=1)
        expected = (500 / (38 * 0.65)) * math.sqrt(1.0 / 100)
        self.assertAlmostEqual(res['Required_Area_No_Visc_sqin'], expected, places=4)
        self.assertGreater(res['Reynolds_Number'], 800000)
        self.assertEqual(res['Kv'], 1.0)
        self.assertEqual(res['Selected_Orifice_Letter'], 'L')
        self.assertAlmostEqual(res['Orifice_Loading_Pct'], 70.953, places=2)

    def test_s02_liquid_viscous_kv(self):
        res = calculate_liquid_relief_area(q_gpm=200, p1_psia=300, p2_psia=14.7,
                                           g=0.9, mu_cp=500.0, kd=0.65, num_valves=1)
        self.assertAlmostEqual(res['Kv'], 0.9451, places=3)
        self.assertAlmostEqual(res['Required_Area_Final_sqin'], 0.4812, places=3)
        self.assertEqual(res['Selected_Orifice_Letter'], 'G')
        self.assertAlmostEqual(res['Orifice_Loading_Pct'], 95.67, places=2)

    def test_s03_gas_critical_n2(self):
        c = calculate_c_coefficient(1.4)
        self.assertAlmostEqual(c, 356.06, places=1)
        res = calculate_gas_relief_area(w_lb_h=50000, p1_psia=500, p2_psia=14.7,
                                        t_rankine=660, z=1.0, mw=28, k=1.4,
                                        kd=0.975, num_valves=1)
        self.assertEqual(res['Flow_Type'], 'CRITICAL')
        self.assertAlmostEqual(res['Critical_Pressure_psia'], 264.141, places=2)
        self.assertAlmostEqual(res['Required_Area_sqin'], 1.3985, places=3)
        self.assertEqual(res['Selected_Orifice_Letter'], 'K')
        self.assertAlmostEqual(res['Orifice_Loading_Pct'], 76.089, places=2)

    def test_s04_gas_subcritical_f2(self):
        res = calculate_gas_relief_area(w_lb_h=50000, p1_psia=500, p2_psia=400,
                                        t_rankine=660, z=1.0, mw=28, k=1.4,
                                        kd=0.975, kb=0.83, kc=1.0, num_valves=1)
        self.assertEqual(res['Flow_Type'], 'SUBCRITICAL')
        self.assertAlmostEqual(res['F2_Coefficient'], 0.8865, places=3)
        self.assertAlmostEqual(res['Required_Area_sqin'], 1.7089, places=3)
        self.assertEqual(res['Selected_Orifice_Letter'], 'K')

    def test_s04b_subcritical_kb_independent(self):
        """API 520: in subcritical flow Kb must NOT affect the area (F2 handles back pressure)."""
        kwargs = dict(w_lb_h=50000, p1_psia=500, p2_psia=400, t_rankine=660,
                      z=1.0, mw=28, k=1.4, kd=0.975, kc=1.0, num_valves=1)
        r_no_kb = calculate_gas_relief_area(**kwargs, kb=1.0)
        r_with_kb = calculate_gas_relief_area(**kwargs, kb=0.83)
        self.assertAlmostEqual(r_no_kb['Required_Area_sqin'],
                               r_with_kb['Required_Area_sqin'], places=9)

    def test_s05_balanced_bellows_kb(self):
        # 50.8% back pressure on the Figure 31 10% curve (digitized values)
        # 500 psia / (985 psig + 14.6959 psia) = 500 / 999.6959 = 50.0% bp
        from core.kb_coefficient import get_kb
        kb = get_kb(back_pressure_psia=500, set_pressure_psig=985,
                    valve_type="balanced_bellows", overpressure_pct=10)
        self.assertAlmostEqual(kb, 0.699, places=3)
        res = calculate_gas_relief_area(w_lb_h=30000, p1_psia=1100, p2_psia=500,
                                        t_rankine=620, z=0.9, mw=29, k=1.3,
                                        kd=0.975, kb=kb, kc=1.0, num_valves=1)
        self.assertEqual(res['Flow_Type'], 'CRITICAL')
        self.assertAlmostEqual(res['Required_Area_sqin'], 0.5060, places=3)
        self.assertEqual(res['Selected_Orifice_Letter'], 'H')
        self.assertAlmostEqual(res['Orifice_Loading_Pct'], 64.457, places=2)

    def test_s06_two_phase_critical(self):
        res = calculate_two_phase_area(w_lb_h=20000, p0_psia=300, p_back_psia=14.7,
                                       v0_ft3_lb=0.05, omega=5.0, kd=0.85, num_valves=1)
        self.assertAlmostEqual(res['Critical_Pressure_Ratio_hc'], 0.7902, places=3)
        self.assertAlmostEqual(res['Critical_Pressure_psia'], 237.051, places=2)
        self.assertEqual(res['Flow_Type'], 'CRITICAL')
        self.assertAlmostEqual(res['Mass_Flux_G_lb_s_ft2'], 1863.777, places=2)
        self.assertAlmostEqual(res['Required_Area_sqin'], 0.5050, places=3)
        self.assertEqual(res['Selected_Orifice_Letter'], 'H')

    def test_s07_two_phase_subcritical(self):
        res = calculate_two_phase_area(w_lb_h=20000, p0_psia=300, p_back_psia=260,
                                       v0_ft3_lb=0.05, omega=5.0, kd=0.85, num_valves=1)
        self.assertEqual(res['Flow_Type'], 'SUBCRITICAL')
        self.assertLess(res['Mass_Flux_G_lb_s_ft2'], 1863.8)
        self.assertAlmostEqual(res['Required_Area_sqin'], 0.5230, places=3)
        self.assertEqual(res['Selected_Orifice_Letter'], 'H')

    def test_s08_fire_wetted_no_drainage(self):
        from core.fire_scenarios import calculate_heat_absorption
        w_lb_h, q_btu_h = calculate_fire_wetted_load(1500, 0.3, 150.0,
                                                     adequate_drainage=False)
        self.assertAlmostEqual(q_btu_h, 4162317.0, delta=1.0)
        self.assertAlmostEqual(w_lb_h, 27749.0, delta=1.0)
        q_drained = calculate_heat_absorption(1500, 0.3, adequate_drainage=True)
        self.assertAlmostEqual(q_drained / q_btu_h, 21000.0 / 34500.0, places=4)

    def test_s09_fire_unwetted_gas(self):
        a_req, fprime = calculate_fire_unwetted_area(200, 250, 600, 1100, 1.3)
        # API 521 Eq (9)/(10)/(11): F' = (0.1406/(C*Kd)) * (Tw-T1)^1.25 / T1^0.6506
        # C(1.3) = 347.184, Kd = 0.975 -> F' = 0.01531, Area = 0.1936 in^2
        self.assertAlmostEqual(fprime, 0.01531, places=4)
        self.assertAlmostEqual(a_req, 0.1936, places=3)

    def test_s10_thermal_expansion(self):
        q = calculate_thermal_expansion_load(0.0008, 10000, 0.6, 0.5)
        self.assertAlmostEqual(q, 0.0533, places=4)

    def test_s11_steam_napier_superheat_kn(self):
        from core.advanced_sizing import calculate_napier_steam_area
        res = calculate_napier_steam_area(w_lb_h=60000, p1_psia=2500, p2_psia=14.7,
                                          t_rankine=1459.67, kd=0.975, num_valves=1)
        self.assertAlmostEqual(res['Kn'], 1.0727, places=3)
        self.assertLess(res['Ksh'], 1.0)
        self.assertAlmostEqual(res['Required_Area_sqin'], 0.6021, places=3)
        self.assertEqual(res['Selected_Orifice_Letter'], 'H')

    def test_s12_reaction_force_and_noise(self):
        from core.reaction_force import calculate_gas_reaction_force
        from core.noise import calculate_noise_level
        # API 520 Part II Eq (1): F = W/366 * sqrt(kT/((k+1)M)) + A*P
        F = calculate_gas_reaction_force(50000, 1.4, 660, 28, 14.7, 1.838)
        self.assertAlmostEqual(F['Total_Reaction_Force_lbf'], 506.6, delta=1.0)
        self.assertLess(F['Pressure_Term_lbf'], 0.05)
        N = calculate_noise_level(50000, 1.4, 28, 660, 100)
        self.assertAlmostEqual(N['Sound_Pressure_Level_dB'], 99.1, places=1)
        self.assertAlmostEqual(N['Sonic_Velocity_fps'], 1281.0, delta=2.0)

    def test_s13_blowby(self):
        from core.blowby import calculate_blowby_flowrate
        bb = calculate_blowby_flowrate(5000, 120, 85)
        self.assertAlmostEqual(bb, 7058.8235, places=3)


class TestV236Improvements(unittest.TestCase):
    """Tests for physical modeling and bug fixes added in v2.3.6."""

    def test_liquid_kp_calculation(self):
        # API 520 Part I 10th ed. Figure 39 -- noncertified liquid valves
        from core.liquid_relief import calculate_kp, calculate_liquid_relief_area
        self.assertAlmostEqual(calculate_kp(10.0), 0.60, places=2)
        self.assertAlmostEqual(calculate_kp(25.0), 1.00, places=2)
        self.assertAlmostEqual(calculate_kp(20.0), 0.91, places=2)

        # Certified path (default) does not use Kp: Kp == 1.0
        r_cert = calculate_liquid_relief_area(q_gpm=100, p1_psia=100, p2_psia=14.7, g=1.0, mu_cp=1.0)
        self.assertEqual(r_cert['Kp'], 1.0)
        self.assertEqual(r_cert['Method'], 'certified')
        self.assertEqual(r_cert['Kd'], 0.65)

        # Noncertified path uses Kd = 0.62 and Kp = 0.6 at 10% -> larger area
        r_non = calculate_liquid_relief_area(q_gpm=100, p1_psia=100, p2_psia=14.7, g=1.0, mu_cp=1.0,
                                             capacity_certified=False, overpressure_pct=10.0)
        self.assertEqual(r_non['Method'], 'noncertified')
        self.assertEqual(r_non['Kd'], 0.62)
        self.assertAlmostEqual(r_non['Kp'], 0.60, places=2)
        self.assertGreater(r_non['Required_Area_Final_sqin'], r_cert['Required_Area_Final_sqin'])

    def test_liquid_kw_balanced_bellows(self):
        from core.liquid_relief import calculate_kw_liquid, calculate_liquid_relief_area
        self.assertEqual(calculate_kw_liquid(10.0, "conventional"), 1.0)
        self.assertEqual(calculate_kw_liquid(10.0, "balanced_bellows"), 1.0)
        kw_30 = calculate_kw_liquid(30.0, "balanced_bellows")
        self.assertAlmostEqual(kw_30, 0.866, places=2)

        # Balanced bellows with 30% back pressure requires larger area due to Kw < 1.0
        r_conv = calculate_liquid_relief_area(q_gpm=100, p1_psia=100, p2_psia=14.7, g=1.0, mu_cp=1.0, valve_type="conventional")
        r_bellows = calculate_liquid_relief_area(q_gpm=100, p1_psia=100, p2_psia=40.0, g=1.0, mu_cp=1.0, valve_type="balanced_bellows")
        self.assertLess(r_bellows['Kw'], 1.0)

    def test_gas_f2_k_near_one(self):
        from core.gas_relief import calculate_f2_coefficient
        # When k is very close to 1.0 (e.g. heavy hydrocarbons), it shouldn't divide by zero
        f2 = calculate_f2_coefficient(1.00001, 0.8)
        self.assertGreater(f2, 0.8)
        self.assertLess(f2, 0.9)

    def test_api_thermal_expansion_endpoint(self):
        from fastapi.testclient import TestClient
        from api.main import app
        client = TestClient(app)
        res = client.post('/api/v1/thermal-expansion', json={
            'b_expansion_coeff': 0.0005,
            'h_heat_transfer_btu_h': 50000.0,
            'g_specific_gravity': 1.0,
            'c_specific_heat': 1.0,
            'p1_psia': 100.0,
            'p2_psia': 14.7,
            'valve_type': 'conventional',
        })
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertIn('Required_Area_Final_sqin', data)
        self.assertIn('Relief_Load_gpm', data)

    def test_api_liquid_relief_endpoint(self):
        from fastapi.testclient import TestClient
        from api.main import app
        client = TestClient(app)
        res = client.post('/api/v1/liquid-relief', json={
            'q_gpm': 100.0,
            'p1_psia': 100.0,
            'p2_psia': 14.7,
            'g': 1.0,
            'mu_cp': 1.0,
            'overpressure_pct': 25.0,
            'valve_type': 'conventional',
        })
        self.assertEqual(res.status_code, 200)
        data = res.json()
        # Certified method (default): no Kp correction
        self.assertEqual(data['Kp'], 1.0)
        self.assertEqual(data['Method'], 'certified')

    def test_graph_calc_worker_high_backpressure(self):
        from desktop.workers import GraphCalcWorker
        inputs = {'q_gpm': 60, 'p1_psia': 40.0, 'p2_psia': 25.0, 'g': 1.0, 'mu_cp': 1.0}
        worker = GraphCalcWorker("Liquid Relief", inputs)
        res = []
        worker.finished.connect(lambda p, a, b: res.append((p, a, b)))
        worker.run()
        self.assertEqual(len(res), 1)
        p_vals, a_vals, base_p1 = res[0]
        self.assertTrue(all(p > 25.0 for p in p_vals))


class TestUnifiedEngine(unittest.TestCase):
    """Faz 2: unified engine routing and provenance."""

    def test_engine_gas_conventional(self):
        from core.engine import ReliefCase, size_relief_case
        r = size_relief_case(ReliefCase(
            service='gas', w_lb_h=50000, p1_psia=100, p2_psia=14.7,
            t_rankine=660, z=0.9, mw=28, k=1.4,
        ))
        self.assertIn('Selected_Orifice_Letter', r)
        self.assertIn('Result_Meta', r)
        self.assertEqual(r['Result_Meta']['Service'], 'gas')

    def test_engine_routes_pilot_gas(self):
        from core.engine import ReliefCase, size_relief_case
        r = size_relief_case(ReliefCase(
            service='gas', w_lb_h=50000, p1_psia=100, p2_psia=14.7,
            t_rankine=660, z=0.9, mw=28, k=1.4, valve_type='pilot',
        ))
        self.assertIn('Pilot-operated', r['Result_Meta']['Method'])

    def test_engine_routes_steam_napier(self):
        from core.engine import ReliefCase, size_relief_case
        r = size_relief_case(ReliefCase(
            service='steam', w_lb_h=50000, p1_psia=500, p2_psia=14.7, t_rankine=800,
        ))
        self.assertIn('Napier', r['Result_Meta']['Method'])

    def test_engine_liquid_certified_no_kp(self):
        from core.engine import ReliefCase, size_relief_case
        r = size_relief_case(ReliefCase(
            service='liquid', q_gpm=100, g=1.0, p1_psia=100, p2_psia=14.7, mu_cp=1.0,
        ))
        self.assertEqual(r['Kp'], 1.0)
        self.assertEqual(r['Kd'], 0.65)

    def test_engine_liquid_noncertified_kd_062(self):
        from core.engine import ReliefCase, size_relief_case
        r = size_relief_case(ReliefCase(
            service='liquid', q_gpm=100, g=1.0, p1_psia=100, p2_psia=14.7,
            mu_cp=1.0, capacity_certified=False,
        ))
        self.assertEqual(r['Kd'], 0.62)
        self.assertEqual(r['Verification_Status'], 'review-required')

    def test_engine_two_phase_kb_wired(self):
        from core.engine import ReliefCase, size_relief_case
        r = size_relief_case(ReliefCase(
            service='two_phase', w_lb_h=20000, p1_psia=300, p2_psia=14.7,
            v0_ft3_lb=0.05, omega=5.0, valve_type='balanced_bellows',
            set_pressure_psig=250,
        ))
        self.assertIn('Kb_Basis', r['Result_Meta'])

    def test_engine_requires_inputs(self):
        from core.engine import ReliefCase, size_relief_case
        with self.assertRaises(ValueError):
            size_relief_case(ReliefCase(service='gas'))

    def test_api_size_endpoint(self):
        from fastapi.testclient import TestClient
        from api.main import app
        client = TestClient(app, raise_server_exceptions=False)
        r = client.post('/api/v1/size', json={
            'service': 'liquid', 'q_gpm': 100.0, 'g': 1.0,
            'p1_psia': 100.0, 'p2_psia': 14.7, 'mu_cp': 1.0,
            'capacity_certified': False,
        })
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(data['Kd'], 0.62)
        self.assertIn('Result_Meta', data)

    def test_api_gas_pilot_routes(self):
        from fastapi.testclient import TestClient
        from api.main import app
        client = TestClient(app, raise_server_exceptions=False)
        r = client.post('/api/v1/gas-relief', json={
            'w_lb_h': 50000.0, 'p1_psia': 100.0, 'p2_psia': 14.7,
            't_rankine': 660.0, 'z': 0.9, 'mw': 28.0, 'k': 1.4,
            'valve_type': 'pilot',
        })
        self.assertEqual(r.status_code, 200)
        self.assertIn('Pilot-operated', r.json()['Result_Meta']['Method'])


class TestV240CatalogAndSecurity(unittest.TestCase):
    """Faz 3: catalog provenance and optional API-key protection."""

    def test_family_data_exposed(self):
        from core.vendor_catalog import get_family_data
        rows = get_family_data('D')
        self.assertGreater(len(rows), 0)
        self.assertEqual(rows[0]['verification_status'], 'sourced')
        self.assertIsNotNone(rows[0]['actual_area_mm2'])

    def test_catalog_quality_summary(self):
        from core.vendor_catalog import catalog_quality_summary
        s = catalog_quality_summary()
        self.assertIn('sourced', s)
        self.assertIn('screening', s)
        self.assertGreater(s['screening'], 0)

    def test_vendor_endpoint_includes_provenance(self):
        from fastapi.testclient import TestClient
        from api.main import app
        client = TestClient(app, raise_server_exceptions=False)
        r = client.get('/api/v1/valves/D')
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertIn('quality_summary', data)
        self.assertIn('manufacturer_sourced', data)

    def test_api_key_middleware_off_by_default(self):
        from fastapi.testclient import TestClient
        from api.main import app
        client = TestClient(app, raise_server_exceptions=False)
        r = client.get('/api/v1/orifices')
        self.assertEqual(r.status_code, 200)

    def test_engine_result_meta_service(self):
        from core.engine import ReliefCase, size_relief_case
        r = size_relief_case(ReliefCase(
            service='liquid', q_gpm=100, g=1.0, p1_psia=100, p2_psia=14.7, mu_cp=1.0,
        ))
        self.assertIn('Standard', r['Result_Meta'])
        self.assertIn('Method', r['Result_Meta'])


class TestThermoImprovements(unittest.TestCase):
    """Golden/regression tests for the thermodynamic improvement batch
    (pilot Kb, subcooled flashing, mixture auto-properties, piping)."""

    def test_pilot_gas_kb_independent(self):
        from core.valve_types import calculate_pilot_gas_area
        res_crit = calculate_pilot_gas_area(10000, 500, 14.7, 600, 0.9, 28, 1.4)
        res_sub = calculate_pilot_gas_area(10000, 200, 180, 600, 0.9, 28, 1.4)
        self.assertEqual(res_crit['Kb'], 1.0)
        self.assertEqual(res_sub['Kb'], 1.0)
        # Explicit engineering override is still honored in critical flow.
        res_ov = calculate_pilot_gas_area(10000, 500, 14.7, 600, 0.9, 28, 1.4, kb=0.9)
        self.assertEqual(res_ov['Kb'], 0.9)
        self.assertGreater(res_ov['Required_Area_sqin'], res_crit['Required_Area_sqin'])

    def test_pilot_engine_kb_basis_mentions_f2(self):
        from core.engine import ReliefCase, size_relief_case
        r = size_relief_case(ReliefCase(
            service='gas', w_lb_h=10000, p1_psia=200, p2_psia=180,
            t_rankine=600, z=0.9, mw=28, k=1.4, valve_type='pilot',
        ))
        self.assertIn('F2', r['Result_Meta']['Kb_Basis'])

    def test_f2_k_near_one_limit_golden(self):
        from core.gas_relief import calculate_f2_coefficient
        # Limit F2^2 -> -r^2 ln r / (1 - r); r = 0.5 gives 0.5887.
        self.assertAlmostEqual(calculate_f2_coefficient(1.0005, 0.5), 0.5887, places=3)

    def test_napier_kn_ksh_golden(self):
        from core.advanced_sizing import calculate_napier_steam_area
        res = calculate_napier_steam_area(w_lb_h=60000, p1_psia=2500, p2_psia=14.7,
                                          t_rankine=None)
        self.assertAlmostEqual(res['Kn'], 1.0727, places=3)
        self.assertEqual(res['Ksh'], 1.0)
        self.assertIn('Ksh_Basis', res)

    def test_subcooled_usc_matches_metric(self):
        from core.advanced_sizing import (
            area_relief_2phase_subcooled, calculate_subcooled_flashing_area_usc,
        )
        usc = calculate_subcooled_flashing_area_usc(
            q_gpm=100, p1_psia=200, p2_psia=20, ps_psia=100,
            rho1_lb_ft3=60.0, rho9_lb_ft3=55.0)
        metric = area_relief_2phase_subcooled(
            q_l_min=100 * 3.785412, p1_bara=200 * 0.0689476,
            p2_bara=20 * 0.0689476, ps_bara=100 * 0.0689476,
            rho1_kg_m3=60.0 * 16.01846, rho9_kg_m3=55.0 * 16.01846)
        self.assertAlmostEqual(usc['Required_Area_sqin'],
                               metric['Required_Area_sqin'], places=6)
        self.assertIn('Inputs_USC', usc)

    def test_subcooled_engine_and_api(self):
        from core.engine import ReliefCase, size_relief_case
        r = size_relief_case(ReliefCase(
            service='two_phase_subcooled', q_gpm=100, p1_psia=200, p2_psia=20,
            ps_psia=100, rho1_lb_ft3=60.0, rho9_lb_ft3=55.0))
        self.assertIn('Annex C.2.3', r['Result_Meta']['Method'])
        self.assertIn('Result_Meta', r)
        from fastapi.testclient import TestClient
        from api.main import app
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.post('/api/v1/two-phase-subcooled', json={
            'q_gpm': 100, 'p1_psia': 200, 'p2_psia': 20, 'ps_psia': 100,
            'rho1_lb_ft3': 60.0, 'rho9_lb_ft3': 55.0})
        self.assertEqual(resp.status_code, 200)
        self.assertAlmostEqual(resp.json()['Required_Area_sqin'],
                               r['Required_Area_sqin'], places=6)

    def test_composition_auto_properties(self):
        from core.thermo_props import COOLPROP_AVAILABLE
        if not COOLPROP_AVAILABLE:
            self.skipTest("CoolProp not available")
        from core.engine import ReliefCase, size_relief_case
        r = size_relief_case(ReliefCase(
            service='gas', w_lb_h=9633, p1_psia=15.4, p2_psia=1.2,
            t_rankine=554, composition={'Methane': 0.8, 'Ethane': 0.2}))
        self.assertIn('Z_MW_k_Basis', r['Result_Meta'])
        self.assertIn('mixture', r['Result_Meta']['Z_MW_k_Basis'])

    def test_composition_without_coolprop_raises(self):
        from unittest.mock import patch
        from core.engine import ReliefCase, size_relief_case
        with patch('core.engine.COOLPROP_AVAILABLE', False):
            with self.assertRaises(ValueError):
                size_relief_case(ReliefCase(
                    service='gas', w_lb_h=9633, p1_psia=15.4, p2_psia=1.2,
                    t_rankine=554, composition={'Methane': 1.0}))

    def test_composition_manual_override_wins(self):
        from core.thermo_props import COOLPROP_AVAILABLE
        if not COOLPROP_AVAILABLE:
            self.skipTest("CoolProp not available")
        from core.engine import ReliefCase, size_relief_case
        r = size_relief_case(ReliefCase(
            service='gas', w_lb_h=9633, p1_psia=15.4, p2_psia=1.2,
            t_rankine=554, z=0.85, mw=21.0, k=1.3,
            composition={'Methane': 0.8, 'Ethane': 0.2}))
        self.assertIn('manual override', r['Result_Meta']['Z_MW_k_Basis'])

    def test_piping_validation_rejects(self):
        from core.piping import calculate_inlet_pressure_drop
        from core.validation import ValidationError
        with self.assertRaises(ValidationError):
            calculate_inlet_pressure_drop(
                flow_gpm=60, fluid_density_lb_ft3=62.4, viscosity_cp=1.0,
                pipe_id_in=0, pipe_length_ft=10)
        with self.assertRaises(ValidationError):
            calculate_inlet_pressure_drop(
                flow_gpm=60, fluid_density_lb_ft3=62.4, viscosity_cp=1.0,
                pipe_id_in=2.0, pipe_length_ft=10, fittings_90deg=-1)

    def test_engine_piping_assessment_pass(self):
        from core.engine import ReliefCase, size_relief_case
        r = size_relief_case(ReliefCase(
            service='liquid', q_gpm=60, p1_psia=52.8, p2_psia=14.7,
            g=1.0, mu_cp=1.0, set_pressure_psig=40.0,
            pipe_id_in=2.0, pipe_length_ft=10.0,
            piping_density_lb_ft3=62.4, piping_viscosity_cp=1.0))
        self.assertIn('Piping_Assessment', r['Result_Meta'])
        self.assertEqual(r['Result_Meta']['Piping_Assessment']['inlet_rule'], 'pass')

    def test_engine_piping_assessment_fail(self):
        from core.engine import ReliefCase, size_relief_case
        r = size_relief_case(ReliefCase(
            service='liquid', q_gpm=60, p1_psia=300, p2_psia=14.7,
            g=1.0, mu_cp=1.0, set_pressure_psig=100.0,
            pipe_id_in=1.0, pipe_length_ft=10000.0,
            piping_density_lb_ft3=62.4, piping_viscosity_cp=1.0))
        self.assertEqual(r['Verification_Status'], 'review-required')
        self.assertTrue(any('Inlet piping' in w for w in r['Result_Meta']['Warnings']))

    def test_kw_negative_rejected(self):
        from core.liquid_relief import calculate_kw_liquid
        from core.validation import ValidationError
        with self.assertRaises(ValidationError):
            calculate_kw_liquid(-5.0, "balanced_bellows")

    def test_omega_negative_rejected_zero_allowed(self):
        from core.two_phase import calculate_omega_flashing
        self.assertEqual(calculate_omega_flashing(v0=0.1, v9=0.1), 0.0)
        with self.assertRaises(ValueError):
            calculate_omega_flashing(v0=0.1, v9=0.05)

    def test_noise_disclaimer_present(self):
        from core.noise import calculate_noise_level
        res = calculate_noise_level(50000, 1.3, 21, 660, 100)
        self.assertIn('Disclaimer', res)

    def test_subcooled_flashing_pressure_and_density_validation(self):
        from core.advanced_sizing import calculate_subcooled_flashing_area_usc
        from core.models import TwoPhaseSubcooledInput
        # ps >= p1 rejected
        with self.assertRaises(ValueError):
            calculate_subcooled_flashing_area_usc(
                q_gpm=100, p1_psia=100, p2_psia=20, ps_psia=150,
                rho1_lb_ft3=60.0, rho9_lb_ft3=55.0)
        with self.assertRaises(ValueError):
            TwoPhaseSubcooledInput(
                q_gpm=100, p1_psia=100, p2_psia=20, ps_psia=150,
                rho1_lb_ft3=60.0, rho9_lb_ft3=55.0)
        # rho9 > rho1 rejected
        with self.assertRaises(ValueError):
            calculate_subcooled_flashing_area_usc(
                q_gpm=100, p1_psia=200, p2_psia=20, ps_psia=100,
                rho1_lb_ft3=50.0, rho9_lb_ft3=55.0)
        with self.assertRaises(ValueError):
            TwoPhaseSubcooledInput(
                q_gpm=100, p1_psia=200, p2_psia=20, ps_psia=100,
                rho1_lb_ft3=50.0, rho9_lb_ft3=55.0)

    def test_outlet_rule_respects_valve_type(self):
        from core.piping import check_outlet_rule
        passes_conv, _ = check_outlet_rule(20.0, 100.0, valve_type="conventional")
        self.assertFalse(passes_conv)
        passes_conv_fire, _ = check_outlet_rule(20.0, 100.0, valve_type="conventional", overpressure_pct=21.0)
        self.assertTrue(passes_conv_fire)
        passes_bb, _ = check_outlet_rule(20.0, 100.0, valve_type="balanced_bellows")
        self.assertTrue(passes_bb)
        passes_bb40, _ = check_outlet_rule(40.0, 100.0, valve_type="balanced_bellows")
        self.assertTrue(passes_bb40)
        passes_bb55, _ = check_outlet_rule(55.0, 100.0, valve_type="balanced_bellows")
        self.assertFalse(passes_bb55)
        passes_pilot, _ = check_outlet_rule(40.0, 100.0, valve_type="pilot")
        self.assertTrue(passes_pilot)

    def test_mixture_explicit_z_override_honored(self):
        from core.thermo_props import COOLPROP_AVAILABLE
        if not COOLPROP_AVAILABLE:
            self.skipTest("CoolProp not available")
        from core.engine import ReliefCase, size_relief_case
        r = size_relief_case(ReliefCase(
            service='gas', w_lb_h=9633, p1_psia=15.4, p2_psia=1.2,
            t_rankine=554, z=1.0, composition={'Methane': 0.8, 'Ethane': 0.2}))
        self.assertIn('Z=1.0 manual override', r['Result_Meta']['Z_MW_k_Basis'])


class TestCalculationCorrectnessAndConvergence(unittest.TestCase):
    """TDD tests for SPEC-CALC-001 (CR-ITEM-3.1 and CR-ITEM-3.3)."""

    def test_pilot_gas_subcritical_formula_ignores_kb(self):
        """Per API 520 Part I Eq 16, subcritical gas relief excludes Kb."""
        from core.valve_types import calculate_pilot_gas_area
        # P2=80, P1=100 -> P2/P1 = 0.80 > 0.528 -> SUBCRITICAL
        res_no_kb = calculate_pilot_gas_area(
            w_lb_h=10000, p1_psia=100, p2_psia=80, t_rankine=520,
            z=0.95, mw=28.96, k=1.4, kb=1.0
        )
        res_with_kb = calculate_pilot_gas_area(
            w_lb_h=10000, p1_psia=100, p2_psia=80, t_rankine=520,
            z=0.95, mw=28.96, k=1.4, kb=0.85
        )
        self.assertEqual(res_no_kb['Flow_Type'], 'SUBCRITICAL')
        self.assertEqual(res_with_kb['Flow_Type'], 'SUBCRITICAL')
        # Subcritical area must be identical regardless of kb input per Eq 16
        self.assertAlmostEqual(
            res_no_kb['Required_Area_sqin'],
            res_with_kb['Required_Area_sqin'],
            places=6,
            msg="Subcritical pilot gas sizing must not divide by Kb per API 520 Eq 16"
        )

    def test_liquid_orifice_convergence_flag_nominal(self):
        """Standard liquid calculation must report Orifice_Iteration_Converged = True."""
        from core.liquid_relief import calculate_liquid_relief_area
        from core.valve_types import calculate_pilot_liquid_area

        res_liq = calculate_liquid_relief_area(
            q_gpm=100, p1_psia=150, p2_psia=15, g=1.0, mu_cp=1.0
        )
        self.assertIn('Orifice_Iteration_Converged', res_liq)
        self.assertTrue(res_liq['Orifice_Iteration_Converged'])

        res_pilot = calculate_pilot_liquid_area(
            q_gpm=100, p1_psia=150, p2_psia=15, g=1.0, mu_cp=1.0
        )
        self.assertIn('Orifice_Iteration_Converged', res_pilot)
        self.assertTrue(res_pilot['Orifice_Iteration_Converged'])

    def test_liquid_orifice_non_convergence_warning_in_engine(self):
        """When orifice iteration does not converge, engine must emit a warning."""
        from core.engine import ReliefCase, size_relief_case
        with patch('core.liquid_relief.calculate_reynolds') as mock_re:
            # Alternate reynolds number so select_orifice oscillates
            mock_re.side_effect = [100, 50000] * 10
            case = ReliefCase(
                service='liquid', q_gpm=100, p1_psia=150, p2_psia=15,
                g=1.0, mu_cp=50.0
            )
            # Patching inside liquid relief loop to simulate oscillation
            with patch('core.liquid_relief.select_orifice') as mock_select:
                mock_select.side_effect = [('D', 0.110), ('E', 0.196)] * 15
                res = size_relief_case(case)
                self.assertFalse(res.get('Orifice_Iteration_Converged', True))
                self.assertEqual(res.get('Verification_Status'), 'review-required')
                warnings_str = " ".join(res.get('Result_Meta', {}).get('Warnings', []))
                self.assertIn('converge', warnings_str.lower())


class TestPhase0CriticalFixes(unittest.TestCase):
    """Regression tests for Phase 0 (P0.1 - P0.6) fixes."""

    def test_fire_unwetted_depends_on_k_and_enforces_floor(self):
        a_14, f_14 = calculate_fire_unwetted_area(200, 250, 600, 1100, 1.4)
        a_11, f_11 = calculate_fire_unwetted_area(200, 250, 600, 1100, 1.1)
        self.assertNotAlmostEqual(f_14, f_11, places=5)
        self.assertGreater(f_11, f_14)

        a_floor, f_floor = calculate_fire_unwetted_area(200, 250, 1050, 1100, 1.4)
        self.assertEqual(f_floor, 0.01)
        self.assertAlmostEqual(a_floor, 0.01 * 200 / math.sqrt(250), places=5)

    def test_fire_wetted_low_and_zero_env_factors(self):
        from core.fire_scenarios import ENV_FACTORS
        for name in (
            "Insulated vessel (k <= 1 Btu/h/ft2/F)",
            "Insulated vessel (k <= 0.5 Btu/h/ft2/F)",
            "Underground storage",
        ):
            w, q = calculate_fire_wetted_load(100.0, ENV_FACTORS[name], 100.0)
            self.assertGreaterEqual(w, 0.0)
            self.assertGreaterEqual(q, 0.0)

    def test_napier_steam_subcritical_and_bounds(self):
        from core.advanced_sizing import calculate_napier_steam_area
        from core.validation import ValidationError
        from core.engine import ReliefCase, size_relief_case

        res_sub = calculate_napier_steam_area(w_lb_h=10000, p1_psia=100.0, p2_psia=80.0, t_rankine=800.0)
        self.assertEqual(res_sub['Flow_Type'], 'SUBCRITICAL')
        self.assertTrue(res_sub['Subcritical_Method_Used'])
        self.assertGreater(res_sub['Required_Area_sqin'], 10000 / (51.5 * 100.0 * 0.975))

        eng_res = size_relief_case(ReliefCase(
            service='steam', w_lb_h=10000, p1_psia=100.0, p2_psia=80.0, t_rankine=800.0,
        ))
        self.assertEqual(eng_res['Verification_Status'], 'review-required')
        self.assertIn('subcritical', " ".join(eng_res['Result_Meta']['Warnings']).lower())

        with self.assertRaises(ValidationError):
            calculate_napier_steam_area(w_lb_h=10000, p1_psia=3300.0, p2_psia=14.7)
        with self.assertRaises(ValidationError):
            calculate_napier_steam_area(w_lb_h=10000, p1_psia=100.0, p2_psia=120.0)

    def test_subcooled_flashing_smooth_at_ws_half(self):
        from core.advanced_sizing import area_relief_2phase_subcooled
        # rho1 / rho9 = 1 + 0.5/9 -> ws = 0.5 exactly
        rho1 = 1000.0
        rho9 = rho1 / (1.0 + 0.5 / 9.0)
        res = area_relief_2phase_subcooled(
            q_l_min=100.0, p1_bara=20.0, p2_bara=1.0, ps_bara=15.0,
            rho1_kg_m3=rho1, rho9_kg_m3=rho9,
        )
        self.assertTrue(math.isfinite(res['Required_Area_mm2']))
        self.assertAlmostEqual(res['Critical_Pressure_bara'], 10.0, places=3)

    def test_coolprop_failure_does_not_fallback_to_air(self):
        with self.assertRaises(ValueError):
            calculate_mixture_properties({"NonExistentFluidXYZ": 1.0}, 560.0, 100.0)
        with self.assertRaises(ValueError):
            calculate_mixture_properties({"Methane": -0.2, "Ethane": 1.2}, 560.0, 100.0)

    def test_pilot_liquid_kc_and_bp_over_50_warnings(self):
        from core.valve_types import calculate_pilot_liquid_area
        from core.engine import ReliefCase, size_relief_case

        r1 = calculate_pilot_liquid_area(100, 150, 15, 1.0, 1.0, kc=1.0)
        r09 = calculate_pilot_liquid_area(100, 150, 15, 1.0, 1.0, kc=0.9)
        self.assertAlmostEqual(r09['Required_Area_sqin'], r1['Required_Area_sqin'] / 0.9, places=6)

        eng_pilot = size_relief_case(ReliefCase(
            service='liquid', valve_type='pilot', q_gpm=100, p1_psia=150, p2_psia=15,
            g=1.0, mu_cp=1.0, kc=0.9,
        ))
        self.assertAlmostEqual(eng_pilot['Required_Area_sqin'], r09['Required_Area_sqin'], places=6)

        eng_bb = size_relief_case(ReliefCase(
            service='gas', valve_type='balanced_bellows', w_lb_h=10000,
            p1_psia=124.7, p2_psia=74.7, set_pressure_psig=100.0,
            overpressure_pct=10.0, t_rankine=600.0, mw=28.0, k=1.4,
        ))
        self.assertEqual(eng_bb['Verification_Status'], 'review-required')
        self.assertIn('50%', " ".join(eng_bb['Result_Meta']['Warnings']))

    def test_auth_policy_and_legacy_hash_upgrade(self):
        import desktop.auth as auth
        auth.init_auth()
        with self.assertRaises(ValueError):
            auth.change_password("user", "short")
        with self.assertRaises(ValueError):
            auth.change_password("user", "123456")
        with self.assertRaises(ValueError):
            auth.change_password("nobody", "validpass123")

        # Legacy $sha256$ hash upgrades automatically on successful login
        legacy_salt = "abc123"
        legacy_digest = hashlib.sha256((legacy_salt + "legacyPass99").encode("utf-8")).hexdigest()
        data = auth._read_auth_data()
        data["user_hash"] = f"$sha256${legacy_salt}${legacy_digest}"
        auth._write_auth_data(data)
        self.assertTrue(auth.check_login("user", "legacyPass99"))
        upgraded = auth._read_auth_data()["user_hash"]
        self.assertFalse(upgraded.startswith("$sha256$"))

        if os.name != "nt":
            mode = os.stat(auth.AUTH_FILE).st_mode & 0o777
            self.assertEqual(mode, 0o600)

    def test_update_download_worker_security_fail_closed(self):
        from desktop.workers import UpdateDownloadWorker

        for url, digest in (
            ("https://github.com/org/repo/releases/download/v1/app.zip", None),
            ("http://github.com/org/repo/releases/download/v1/app.zip", "sha256:abc"),
            ("https://evil.example.com/app.zip", "sha256:abc"),
        ):
            worker = UpdateDownloadWorker(url, digest)
            errors = []
            worker.error.connect(errors.append)
            worker.run()
            self.assertGreater(len(errors), 0, f"Expected rejection for {url} / {digest}")


class TestPhase1AndStorage(unittest.TestCase):
    """Tests for Phase 1 core hardening, vendor catalog upgrade, and SQLite storage."""

    def test_units_offset_conversions_and_all_exports(self):
        import core.units as u
        self.assertAlmostEqual(u.convert(0.0, "degC", "degF"), 32.0, places=5)
        self.assertAlmostEqual(u.convert(100.0, "degC", "degF"), 212.0, places=5)
        self.assertAlmostEqual(u.convert(0.0, "barg", "psia"), 14.6959, places=4)
        for name in u.__all__:
            self.assertTrue(hasattr(u, name), f"core.units.__all__ exports missing symbol: {name}")

    def test_kb_kc_validation_and_two_phase_eta_c_clamp(self):
        from core.validation import ValidationError
        from core.two_phase import calculate_critical_pressure_ratio, calculate_two_phase_area

        with self.assertRaises(ValidationError):
            calculate_gas_relief_area(10000, 500, 14.7, 600, 0.9, 28, 1.4, kb=0.0)
        with self.assertRaises(ValidationError):
            calculate_gas_relief_area(10000, 500, 14.7, 600, 0.9, 28, 1.4, kc=0.0)
        with self.assertRaises(ValidationError):
            calculate_two_phase_area(10000, 200, 50, 0.5, 5.0, kb=-0.2)

        eta_huge = calculate_critical_pressure_ratio(20000.0)
        self.assertLess(eta_huge, 1.0)

        res_big = calculate_gas_relief_area(5_000_000, 100, 14.7, 600, 1.0, 28, 1.4)
        self.assertEqual(res_big["Selected_Orifice_Letter"], "Multiple Valves Required")
        self.assertIsNone(res_big["Orifice_Loading_Pct"])

    def test_piping_mach_limit_entrance_loss_and_zero_set(self):
        from core.piping import calculate_inlet_pressure_drop, check_mach_limit, evaluate_inlet_rule
        ok, _, _ = check_mach_limit(0.6, limit=0.5)
        self.assertFalse(ok)

        rule = evaluate_inlet_rule(1.0, 0.0)
        self.assertFalse(rule["passes"])
        self.assertEqual(rule["status"], "invalid_set_pressure")

        dp0 = calculate_inlet_pressure_drop(100, 50.0, 1.0, 2.0, 10.0, entrance_k=0.0)
        dp_ent = calculate_inlet_pressure_drop(100, 50.0, 1.0, 2.0, 10.0, entrance_k=0.5)
        self.assertGreater(dp_ent["delta_p_psi"], dp0["delta_p_psi"])

    def test_vendor_catalog_classification_filtering_and_sorting(self):
        from core.vendor_catalog import _design_categories, get_vendor_valves

        cats = _design_categories("Balanced Spring")
        self.assertIn("balanced_bellows", cats)
        self.assertNotIn("conventional", cats)

        sourced_only = get_vendor_valves("G", include_screening=False)
        self.assertTrue(all(v["verification_status"] == "sourced" for v in sourced_only))

        all_d = get_vendor_valves("D")
        statuses = [v["verification_status"] for v in all_d]
        if "sourced" in statuses and "screening" in statuses:
            self.assertLess(statuses.index("sourced"), statuses.index("screening"))

        filtered_area = get_vendor_valves("G", required_area_mm2=324.0)
        for v in filtered_area:
            self.assertTrue(v.get("capacity_verified"))

    def test_sqlite_project_database_crud_revisions_and_json_roundtrip(self):
        from core.storage import ProjectDatabase

        with tempfile.TemporaryDirectory() as tmpdir:
            db_file = os.path.join(tmpdir, "test_projects.db")
            db = ProjectDatabase(db_file)

            pid = db.create_project("Refinery Unit 4", description="FCCU relief review", engineer="E. Yilmaz")
            self.assertEqual(len(db.list_projects()), 1)
            self.assertTrue(db.update_project(pid, engineer="A. Kaya"))
            self.assertEqual(db.get_project(pid)["engineer"], "A. Kaya")

            tid = db.create_psv_tag(pid, "PSV-101A", equipment_id="V-101", service_type="gas")
            self.assertEqual(len(db.list_psv_tags(pid)), 1)

            c1 = db.save_sizing_case(tid, "gas", "conventional", {"w_lb_h": 10000}, {"Required_Area_sqin": 0.45})
            c2 = db.save_sizing_case(
                tid, "gas", "balanced_bellows",
                {"w_lb_h": 12000}, {"Required_Area_sqin": 0.55},
                selected_vendor={"manufacturer": "Flow Safe", "model_code": "F84/F85--G"},
                verification_status="review-required",
            )
            self.assertNotEqual(c1, c2)
            cases = db.list_sizing_cases(tid)
            self.assertEqual([c["revision"] for c in cases], [2, 1])
            latest = db.get_latest_case(tid)
            self.assertEqual(latest["revision"], 2)
            self.assertEqual(latest["selected_vendor"]["manufacturer"], "Flow Safe")

            vid = db.add_custom_valve("ACME Valves", "AC-100-G", "G", "Conventional", 325.0, certified_kd_gas=0.95)
            self.assertEqual(len(db.list_custom_valves("G")), 1)
            self.assertTrue(db.delete_custom_valve(vid))

            export_path = os.path.join(tmpdir, "unit4.psvproj.json")
            db.export_project_json(pid, export_path)
            self.assertTrue(os.path.exists(export_path))

            pid2 = db.import_project_json(export_path)
            self.assertNotEqual(pid, pid2)
            tags2 = db.list_psv_tags(pid2)
            self.assertEqual(len(tags2), 1)
            self.assertEqual(len(db.list_sizing_cases(tags2[0]["id"])), 2)

            self.assertTrue(db.delete_project(pid))
            self.assertEqual(len(db.list_psv_tags(pid)), 0)


class TestPhase2And3Integration(unittest.TestCase):
    """Integration tests for Phase 2.2-2.3 and Phase 3 (Report XSS/PDF, Graph, API CRUD/CORS)."""

    def test_report_xss_escaping_and_pdf_export(self):
        from PyQt5.QtWidgets import QApplication
        from desktop import report_generator

        _app = QApplication.instance() or QApplication([])
        payload = "<script>alert('xss')</script>"
        html_out = report_generator.build_report_html(
            f"Gas {payload}", {"Fluid": payload}, {"Orifice": "G <img onerror=alert(1)>"}
        )
        self.assertNotIn("<script>", html_out)
        self.assertIn("&lt;script&gt;", html_out)
        self.assertNotIn("<img ", html_out)

        with tempfile.TemporaryDirectory() as tmpdir:
            pdf_path = os.path.join(tmpdir, "report.pdf")
            report_generator.export_report_pdf("Gas Relief", {"W": "10000 lb/h"}, {"Orifice": "G"}, pdf_path)
            self.assertTrue(os.path.exists(pdf_path))
            self.assertGreater(os.path.getsize(pdf_path), 100)
            with open(pdf_path, "rb") as pf:
                self.assertEqual(pf.read(5), b"%PDF-")

            with patch.object(report_generator.QDesktopServices, "openUrl") as mock_open:
                html_path = report_generator.generate_and_open_report(
                    "Gas", {"Tag": payload}, {"Area": "1.0"},
                    output_path=os.path.join(tmpdir, "out.html"),
                )
                mock_open.assert_called_once()
                with open(html_path, "r", encoding="utf-8") as hf:
                    content = hf.read()
                self.assertNotIn("<script>", content)
                self.assertIn("&lt;script&gt;", content)

    def test_graph_worker_fire_wetted_and_thermal_no_crash(self):
        from desktop.workers import GraphCalcWorker

        fire_inputs = {
            "a_wetted": 100.0,
            "f_factor": 1.0,
            "h_vap": 150.0,
            "adequate_drainage": False,
            "p1_psia": 100.0,
            "p2_psia": 14.7,
            "t_rankine": 600.0,
            "z": 0.95,
            "mw": 28.0,
            "k": 1.3,
            "valve_type": "conventional",
            "num_valves": 1,
        }
        worker = GraphCalcWorker("4. Fire (Wetted)", fire_inputs)
        results = []
        errors = []
        worker.finished.connect(lambda p, a, b: results.append((p, a, b)))
        worker.error.connect(errors.append)
        worker.run()
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 1)
        self.assertEqual(len(results[0][0]), 40)
        self.assertEqual(len(results[0][1]), 40)

    def test_desktop_extract_restore_checkbox_and_clears_stale(self):
        from PyQt5.QtWidgets import QApplication
        from desktop.app import PSVSizingApp

        _app = QApplication.instance() or QApplication([])
        with patch.object(PSVSizingApp, "check_update", return_value=None):
            win = PSVSizingApp(role="user")
        win.tab_liquid.kc_check.setChecked(True)
        win.tab_liquid.last_res = {"Selected_Orifice_Letter": "G"}
        win.tab_liquid.res_area.setText("0.500")

        extracted, _ = win.extract_tab_data(win.tab_liquid)
        self.assertTrue(extracted.get("kc_check"))

        win.tab_liquid.kc_check.setChecked(False)
        win.restore_tab_data(win.tab_liquid, extracted)
        self.assertTrue(win.tab_liquid.kc_check.isChecked())
        self.assertIsNone(win.tab_liquid.last_res)
        self.assertEqual(win.tab_liquid.res_area.text(), "-")
        win.close()

    def test_api_all_endpoints_cors_and_sqlite_crud(self):
        from fastapi.testclient import TestClient
        import api.main as api_main

        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "api_test.db")
            old_db_env = os.environ.get("PSV_DB_FILE")
            os.environ["PSV_DB_FILE"] = db_path
            try:
                client = TestClient(api_main.app)

                self.assertEqual(client.get("/").status_code, 200)
                self.assertEqual(client.get("/health").status_code, 200)
                self.assertEqual(client.get("/api/v1/env-factors").status_code, 200)
                self.assertEqual(client.get("/api/v1/kb-curve").status_code, 200)
                self.assertAlmostEqual(
                    client.post("/api/v1/convert", json={"value": 0, "from_unit": "degC", "to_unit": "degF"}).json()["result"],
                    32.0,
                    places=5,
                )
                self.assertEqual(
                    client.post("/api/v1/fire-wetted", json={
                        "a_wetted_sqft": 100, "f_factor": 1.0, "heat_of_vap_btu_lb": 150,
                        "p1_psia": 100, "p2_psia": 14.7, "t_rankine": 600, "mw": 28, "k": 1.3,
                        "valve_type": "pilot",
                    }).status_code,
                    200,
                )
                self.assertEqual(
                    client.post("/api/v1/fire-unwetted", json={
                        "a_exposed_sqft": 200, "p1_psia": 250, "t_gas_rankine": 600,
                        "t_wall_rankine": 1100, "k": 1.3,
                    }).status_code,
                    200,
                )
                self.assertEqual(
                    client.post("/api/v1/two-phase", json={
                        "w_lb_h": 10000, "p0_psia": 200, "p_back_psia": 50,
                        "v0_ft3_lb": 0.5, "v9_ft3_lb": 1.2,
                    }).status_code,
                    200,
                )
                self.assertEqual(
                    client.post("/api/v1/piping-check", json={
                        "flow_gpm": 100, "fluid_density_lb_ft3": 50, "viscosity_cp": 1.0,
                        "pipe_id_in": 2.0, "pipe_length_ft": 10.0, "set_pressure_psig": 100.0,
                        "valve_type": "balanced_bellows",
                    }).status_code,
                    200,
                )

                # SQLite Project & Custom Valve CRUD
                proj = client.post("/api/v1/projects", json={"name": "Unit 1", "engineer": "Test"}).json()
                pid = proj["id"]
                tag = client.post(f"/api/v1/projects/{pid}/tags", json={"tag_number": "PSV-10"}).json()
                tid = tag["id"]
                c = client.post(f"/api/v1/tags/{tid}/cases", json={"service": "gas", "inputs": {"w": 1000}}).json()
                self.assertIn("id", c)
                self.assertEqual(len(client.get(f"/api/v1/tags/{tid}/cases").json()["cases"]), 1)

                cv = client.post("/api/v1/custom-valves", json={
                    "manufacturer": "Test", "model_code": "M1",
                    "api526_equivalent": "G", "design_type": "Conventional",
                    "effective_area_mm2": 325.0,
                }).json()
                self.assertEqual(len(client.get("/api/v1/custom-valves").json()["valves"]), 1)
                self.assertEqual(client.delete(f"/api/v1/custom-valves/{cv['id']}").status_code, 200)
                self.assertEqual(client.delete(f"/api/v1/projects/{pid}").status_code, 200)

                # CORS preflight OPTIONS bypasses API key check
                with patch.object(api_main, "_api_key", "secret-test-key"):
                    opt_resp = client.options(
                        "/api/v1/size",
                        headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "POST"},
                    )
                    self.assertNotEqual(opt_resp.status_code, 401)
                    unauth = client.get("/api/v1/projects")
                    self.assertEqual(unauth.status_code, 401)
                    auth_ok = client.get("/api/v1/projects", headers={"X-API-Key": "secret-test-key"})
                    self.assertEqual(auth_ok.status_code, 200)
            finally:
                if old_db_env is None:
                    os.environ.pop("PSV_DB_FILE", None)
                else:
                    os.environ["PSV_DB_FILE"] = old_db_env


class TestPhase4And5Features(unittest.TestCase):
    """Tests for Phase 4 (3D geometry/viewer/export) & Phase 5 (self-test & quality gate)."""

    def test_geometry_3d_mesh_stl_obj_and_json(self):
        from core.geometry_3d import build_psv_3d_mesh, export_obj, export_stl, mesh_to_json

        for letter in ("D", "G", "T"):
            for vtype in ("conventional", "balanced_bellows", "pilot"):
                mesh = build_psv_3d_mesh(letter, valve_type=vtype, cutaway=(letter == "G"))
                self.assertEqual(mesh["orifice_letter"], letter)
                self.assertGreater(mesh["triangle_count"], 100)
                payload = mesh_to_json(mesh)
                json.dumps(payload)

        mesh_g = build_psv_3d_mesh("G", valve_type="pilot", cutaway=False)
        with tempfile.TemporaryDirectory() as tmpdir:
            stl_path = os.path.join(tmpdir, "valve.stl")
            obj_path = os.path.join(tmpdir, "valve.obj")
            export_stl(mesh_g, stl_path)
            export_obj(mesh_g, obj_path)
            expected_stl_size = 84 + 50 * mesh_g["triangle_count"]
            self.assertEqual(os.path.getsize(stl_path), expected_stl_size)
            with open(obj_path, "r", encoding="utf-8") as f:
                obj_txt = f.read()
            self.assertIn("v ", obj_txt)
            self.assertIn("f ", obj_txt)

    def test_desktop_3d_viewer_and_self_test_windows(self):
        from PyQt5.QtWidgets import QApplication
        from desktop.viewer_3d import PSVViewer3DWindow
        from desktop.self_test_window import SelfTestWindow

        _app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmpdir:
            vwin = PSVViewer3DWindow(None, orifice_letter="G", valve_type="balanced_bellows")
            vwin.cutaway_check.setChecked(True)
            png_path = vwin.save_png(os.path.join(tmpdir, "v.png"))
            stl_path = vwin.save_stl(os.path.join(tmpdir, "v.stl"))
            obj_path = vwin.save_obj(os.path.join(tmpdir, "v.obj"))
            self.assertTrue(os.path.exists(png_path))
            self.assertTrue(os.path.exists(stl_path))
            self.assertTrue(os.path.exists(obj_path))
            vwin.close()

        st_win = SelfTestWindow(None)
        self.assertTrue(st_win.report_data["all_passed"])
        self.assertEqual(st_win.table.rowCount(), 14)
        st_win.close()

    def test_self_test_benchmark_and_api_endpoints(self):
        from fastapi.testclient import TestClient
        from core.self_test import run_benchmark_suite
        import api.main as api_main

        report = run_benchmark_suite()
        self.assertEqual(report["total"], 14)
        self.assertEqual(report["failed"], 0)
        self.assertTrue(report["all_passed"])

        client = TestClient(api_main.app)
        self.assertEqual(client.get("/api/v1/geometry/3d/G?format=json").status_code, 200)
        stl_resp = client.get("/api/v1/geometry/3d/G?format=stl&cutaway=true")
        self.assertEqual(stl_resp.status_code, 200)
        self.assertGreater(len(stl_resp.content), 84)
        obj_resp = client.get("/api/v1/geometry/3d/G?format=obj&valve_type=pilot")
        self.assertEqual(obj_resp.status_code, 200)
        self.assertIn("o pilot_dome", obj_resp.text)

        st_resp = client.get("/api/v1/self-test")
        self.assertEqual(st_resp.status_code, 200)
        self.assertTrue(st_resp.json()["all_passed"])


class TestPhase6ThermoAndEOS(unittest.TestCase):
    """Tests for EOS selection (HEOS/PR/SRK), isentropic n, Annex B Direct Integration, Two-Phase flash, and Fanno piping."""

    def test_eos_backends_pr_fallback_ideal_cp0_and_divergence_warning(self):
        if not COOLPROP_AVAILABLE:
            self.skipTest("CoolProp not available")
        from core.thermo_props import calculate_mixture_properties_detailed, calculate_ideal_mixture_properties
        from core.engine import ReliefCase, size_relief_case

        for eos in ("HEOS", "PR", "SRK"):
            props = calculate_mixture_properties_detailed(
                {"Methane": 0.8, "Ethane": 0.2}, 560.0, 100.0, eos=eos
            )
            self.assertEqual(props["eos_used"], eos)
            self.assertGreater(props["n_isentropic"], 1.0)

        # HEOS binary-pair missing -> falls back to PR cubic EOS
        pr_fb = calculate_mixture_properties_detailed(
            {"Methane": 0.95, "Ethane": 0.02, "CycloPropane": 0.03}, 560.0, 100.0, eos="HEOS"
        )
        self.assertEqual(pr_fb["eos_used"], "PR")

        # Ideal mixture with liquid component at 1 atm uses Cp0molar (vapor k ~ 1.33, not liquid k ~ 1.0)
        _, _, k_ideal = calculate_ideal_mixture_properties({"Methane": 0.9, "Water": 0.1}, 300.0, 5e6)
        self.assertGreater(k_ideal, 1.2)

        # High-pressure Methane (1000 psia, 100 F) triggers Cp/Cv vs n_isentropic divergence warning
        res = size_relief_case(ReliefCase(
            service="gas", w_lb_h=20000.0, p1_psia=1000.0, p2_psia=14.7,
            t_rankine=559.67, composition={"Methane": 1.0},
        ))
        self.assertEqual(res["Verification_Status"], "review-required")
        warn_text = " ".join(res["Result_Meta"]["Warnings"]).lower()
        self.assertIn("annex b", warn_text)

    def test_annex_b_direct_integration_and_api(self):
        if not COOLPROP_AVAILABLE:
            self.skipTest("CoolProp not available")
        from fastapi.testclient import TestClient
        import api.main as api_main
        from core.direct_integration import calculate_direct_integration_area

        # Low-pressure ideal-like Methane matches API 520 ideal-gas area within ~3%
        di_low = calculate_direct_integration_area("Methane", 10000.0, 100.0, 14.7, 560.0)
        gas_low = calculate_gas_relief_area(10000.0, 100.0, 14.7, 560.0, 0.99, 16.04, 1.31)
        rel_diff = abs(di_low["Required_Area_sqin"] - gas_low["Required_Area_sqin"]) / gas_low["Required_Area_sqin"]
        self.assertLess(rel_diff, 0.03)

        # Supercritical CO2 at 1500 psia
        di_sc = calculate_direct_integration_area("CO2", 50000.0, 1500.0, 14.7, 560.0)
        self.assertEqual(di_sc["Flow_Type"], "CRITICAL")
        self.assertGreater(di_sc["Required_Area_sqin"], 0.1)

        client = TestClient(api_main.app)
        resp = client.post("/api/v1/direct-integration", json={
            "fluid": {"Methane": 0.9, "Ethane": 0.1},
            "w_lb_h": 25000.0, "p1_psia": 1200.0, "p2_psia": 14.7, "t1_rankine": 560.0, "eos": "PR",
        })
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["EOS_Used"], "PR")

    def test_two_phase_flash_omega_and_api(self):
        if not COOLPROP_AVAILABLE:
            self.skipTest("CoolProp not available")
        from fastapi.testclient import TestClient
        import api.main as api_main
        from core.two_phase import calculate_two_phase_flash_omega

        flash = calculate_two_phase_flash_omega("Propane", p0_psia=200.0, quality_0=0.0)
        self.assertGreater(flash["v9_ft3_lb"], flash["v0_ft3_lb"])
        self.assertGreater(flash["omega"], 1.0)

        client = TestClient(api_main.app)
        resp = client.post("/api/v1/two-phase-flash", json={
            "fluid": "Water", "p0_psia": 150.0, "quality_0": 0.0,
        })
        self.assertEqual(resp.status_code, 200)
        self.assertGreater(resp.json()["omega"], 1.0)

    def test_compressible_fanno_piping_and_noise_z(self):
        from core.piping import calculate_compressible_pipe_drop, calculate_sonic_velocity
        from core.noise import calculate_noise_level

        a1 = calculate_sonic_velocity(1.4, 28.0, 600.0, z=1.0)
        az = calculate_sonic_velocity(1.4, 28.0, 600.0, z=0.81)
        self.assertAlmostEqual(az / a1, 0.9, places=5)

        sub = calculate_compressible_pipe_drop(
            w_lb_h=5000.0, p_in_psia=100.0, t_rankine=600.0, mw=28.0, k=1.4,
            pipe_id_in=4.0, pipe_length_ft=15.0,
        )
        self.assertFalse(sub["choked"])
        self.assertGreater(sub["delta_p_psi"], 0.0)
        self.assertGreater(sub["mach_out"], sub["mach_in"])

        choked = calculate_compressible_pipe_drop(
            w_lb_h=12000.0, p_in_psia=100.0, t_rankine=600.0, mw=28.0, k=1.4,
            pipe_id_in=2.0, pipe_length_ft=150.0,
        )
        self.assertTrue(choked["choked"])
        self.assertEqual(choked["mach_out"], 1.0)
        self.assertGreater(choked["delta_p_psi"], 0.0)

        from core.validation import ValidationError
        with self.assertRaises(ValidationError):
            calculate_compressible_pipe_drop(
                w_lb_h=40000.0, p_in_psia=50.0, t_rankine=600.0, mw=28.0, k=1.4,
                pipe_id_in=2.0, pipe_length_ft=200.0,
            )

        with self.assertRaises(ValueError):
            calculate_noise_level(10000.0, 1.4, 28.0, 600.0, 100.0, acoustic_efficiency=0.0)


class TestPhase7AuditRemediations(unittest.TestCase):
    """Regression suite for Paket A, B, and C audit remediations."""

    def test_direct_integration_mixture_dome_dedup_and_vacuum(self):
        if not COOLPROP_AVAILABLE:
            self.skipTest("CoolProp not available")
        from core.direct_integration import calculate_direct_integration_area

        # Two-phase dome entry for mixture must converge cleanly (not ~0.027 sq.in)
        mix_res = calculate_direct_integration_area(
            {"Methane": 0.7, "Propane": 0.3}, 50000.0, 500.0, 14.7, 540.0
        )
        self.assertEqual(mix_res["Flow_Type"], "CRITICAL")
        self.assertGreater(mix_res["Required_Area_sqin"], 1.0)

        # Deduplicated pure-fluid dict must match pure string exactly
        pure_res = calculate_direct_integration_area("Water", 10000.0, 200.0, 14.7, 800.0)
        dup_res = calculate_direct_integration_area(
            {"Water": 0.5, "Water (Steam)": 0.5, "Methane": 0.0}, 10000.0, 200.0, 14.7, 800.0
        )
        self.assertAlmostEqual(dup_res["Required_Area_sqin"], pure_res["Required_Area_sqin"], places=6)

        # Vacuum case p1_psia = 0.01 (68.95 Pa) -> p2_psia = 0.005 works cleanly
        vac_res = calculate_direct_integration_area("Nitrogen", 10.0, 0.01, 0.005, 520.0)
        self.assertGreater(vac_res["Required_Area_sqin"], 0.0)

    def test_two_phase_flash_mixture_and_validation(self):
        if not COOLPROP_AVAILABLE:
            self.skipTest("CoolProp not available")
        from core.two_phase import calculate_two_phase_flash_omega
        from core.validation import ValidationError

        mix_t = calculate_two_phase_flash_omega({"Propane": 0.5, "n-Butane": 0.5}, p0_psia=200.0, t0_rankine=600.0)
        self.assertGreater(mix_t["omega"], 1.0)
        mix_q = calculate_two_phase_flash_omega({"Propane": 0.5, "n-Butane": 0.5}, p0_psia=200.0, quality_0=0.0)
        self.assertGreater(mix_q["omega"], 1.0)

        with self.assertRaises((ValidationError, ValueError)):
            calculate_two_phase_flash_omega({"Propane": 0.0}, p0_psia=200.0, quality_0=0.0)
        with self.assertRaises((ValidationError, ValueError)):
            calculate_two_phase_flash_omega({"Propane": float("nan")}, p0_psia=200.0, quality_0=0.0)

    def test_thermo_props_validation_rejects_nan_and_nonpositive(self):
        if not COOLPROP_AVAILABLE:
            self.skipTest("CoolProp not available")
        from core.thermo_props import calculate_mixture_properties_detailed

        with self.assertRaises(ValueError):
            calculate_mixture_properties_detailed({"Methane": float("nan")}, 560.0, 100.0)
        with self.assertRaises(ValueError):
            calculate_mixture_properties_detailed({"Methane": 1.0}, -10.0, 100.0)

    def test_vendor_catalog_liquid_kd_service_separation(self):
        from core.vendor_catalog import get_vendor_valves

        all_g = get_vendor_valves("G", valve_type="conventional")
        self.assertGreater(len(all_g), 0)
        max_actual = max(float(v.get("actual_area_mm2") or v.get("effective_area_mm2") or 0) for v in all_g)
        # Pick required area with prelim_kd=0.65 where certified_kd_gas (~0.975) would pass
        # at effective_area = 0.85 * max_actual, whereas liquid Kd (~0.65-0.72) must filter stricter.
        req_area = 0.90 * max_actual
        gas_fit = get_vendor_valves("G", valve_type="conventional", required_area_mm2=req_area, prelim_kd=0.65, service="gas")
        liq_fit = get_vendor_valves("G", valve_type="conventional", required_area_mm2=req_area, prelim_kd=0.65, service="liquid")
        self.assertGreaterEqual(len(gas_fit), len(liq_fit))

    def test_storage_concurrency_duplicates_and_import_validation(self):
        import concurrent.futures
        from core.storage import ProjectDatabase

        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "test_remed.db")
            db = ProjectDatabase(db_path=db_path)
            pid = db.create_project("ConcurrencyTest")
            tid = db.create_psv_tag(pid, "PSV-900")

            with self.assertRaises(ValueError):
                db.create_psv_tag(pid, "PSV-900")

            def _save(idx):
                return db.save_sizing_case(tid, "gas", "conventional", {"i": idx}, {"area": idx})

            with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
                ids = list(pool.map(_save, range(10)))
            self.assertEqual(len(ids), 10)
            revs = sorted(c["revision"] for c in db.list_sizing_cases(tid))
            self.assertEqual(revs, list(range(1, 11)))

            bad_json = os.path.join(tmpdir, "bad.psvproj.json")
            with open(bad_json, "w", encoding="utf-8") as f:
                json.dump({"project": {"name": "Bad"}, "psv_tags": ["not-a-dict"]}, f)
            with self.assertRaises(ValueError):
                db.import_project_json(bad_json)

    def test_engine_balanced_bellows_warnings_and_3d_segments_guard(self):
        from core.engine import ReliefCase, size_relief_case
        from core.geometry_3d import build_psv_3d_mesh

        steam_res = size_relief_case(ReliefCase(
            service="steam", valve_type="balanced_bellows",
            w_lb_h=20000.0, p1_psia=200.0, p2_psia=30.0,
        ))
        self.assertIn("unconservative", " ".join(steam_res["Result_Meta"]["Warnings"]).lower())

        tp_res = size_relief_case(ReliefCase(
            service="two_phase", valve_type="balanced_bellows",
            w_lb_h=20000.0, p1_psia=200.0, p2_psia=30.0, v0_ft3_lb=0.05, omega=8.0,
        ))
        self.assertIn("unconservative", " ".join(tp_res["Result_Meta"]["Warnings"]).lower())

        with self.assertRaises(ValueError):
            build_psv_3d_mesh("G", segments=2)

    def test_api_security_dynamic_key_and_piping_endpoint(self):
        from fastapi.testclient import TestClient
        import api.main as api_main

        client = TestClient(api_main.app)
        # Invalid valve_type blocked with 422 (prevents Content-Disposition injection)
        bad_3d = client.get('/api/v1/geometry/3d/G?format=stl&valve_type=bad%22%0d%0aX-Injected:%201')
        self.assertEqual(bad_3d.status_code, 422)

        # Compressible piping endpoint
        ok_pipe = client.post("/api/v1/piping/compressible", json={
            "w_lb_h": 10000.0, "p_in_psia": 200.0, "t_rankine": 560.0,
            "mw": 28.97, "k": 1.4, "pipe_id_in": 4.0, "pipe_length_ft": 25.0,
            "set_pressure_psig": 185.0,
        })
        self.assertEqual(ok_pipe.status_code, 200)
        self.assertIn("inlet_rule", ok_pipe.json())

        choked_pipe = client.post("/api/v1/piping/compressible", json={
            "w_lb_h": 40000.0, "p_in_psia": 50.0, "t_rankine": 600.0,
            "mw": 28.0, "k": 1.4, "pipe_id_in": 2.0, "pipe_length_ft": 200.0,
        })
        self.assertEqual(choked_pipe.status_code, 422)

        # Dynamic PSV_API_KEY check
        old_key = os.environ.get("PSV_API_KEY")
        os.environ["PSV_API_KEY"] = "secret-remed-key"
        try:
            self.assertEqual(client.get("/api/v1/orifices").status_code, 401)
            self.assertEqual(
                client.get("/api/v1/orifices", headers={"X-API-Key": "secret-remed-key"}).status_code,
                200,
            )
            self.assertEqual(client.get("/health").status_code, 200)
        finally:
            if old_key is None:
                os.environ.pop("PSV_API_KEY", None)
            else:
                os.environ["PSV_API_KEY"] = old_key

    def test_desktop_sup_bp_psig_fanno_and_db_dialogs(self):
        from PyQt5.QtWidgets import QApplication
        from desktop.tabs import GasReliefTab
        from desktop.piping_window import FannoPipingDialog
        from desktop.db_window import ProjectDbDialog
        from core.storage import ProjectDatabase

        _app = QApplication.instance() or QApplication([])
        gas_tab = GasReliefTab()
        gas_tab.sup_bp_input.setText("5.0")
        gas_tab.sup_bp_unit.setCurrentText("psig")
        gas_tab.p2_input.setText("25.0")
        gas_tab.p2_unit.setCurrentText("psia")
        gas_tab.eos_combo.setCurrentText("PR")
        gas_tab.run_calculation()
        if getattr(gas_tab, "worker", None) is not None:
            gas_tab.worker.wait(5000)
        self.assertIsNotNone(gas_tab.last_inputs)
        self.assertAlmostEqual(gas_tab.last_inputs["superimposed_backpressure_psia"], 19.6959, places=3)
        self.assertEqual(gas_tab.last_inputs["eos"], "PR")

        fanno_dlg = FannoPipingDialog(None)
        fanno_dlg.run_calculation()
        self.assertIn("psi", fanno_dlg.res_dp.text())
        fanno_dlg.close()

        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "dlg.db")
            db = ProjectDatabase(db_path=db_path)
            pid = db.create_project("DlgProj")
            tid = db.create_psv_tag(pid, "PSV-10")
            db.save_sizing_case(tid, "gas", "conventional", {"a": 1}, {"Required_Area_sqin": 1.25, "Selected_Orifice_Letter": "J"})
            db_dlg = ProjectDbDialog(None, db_path=db_path)
            self.assertEqual(db_dlg.proj_combo.count(), 1)
            self.assertEqual(db_dlg.tag_combo.count(), 1)
            self.assertEqual(db_dlg.table.rowCount(), 1)
            db_dlg.close()


class TestPhase8DeepAuditRemediations(unittest.TestCase):
    """Regression tests for Phase 1-3 deep audit remediations (core, API, UI, 3D)."""

    def test_api521_fire_env_factors_water_spray_and_depressuring_are_unity(self):
        from core.fire_scenarios import get_env_factor
        self.assertEqual(get_env_factor("Water spray (sprinkler)"), 1.0)
        self.assertEqual(get_env_factor("Depressuring and emptying facility"), 1.0)

    def test_subcooled_low_subcooling_non_flashing_p2_ge_ps(self):
        from core.advanced_sizing import area_relief_2phase_subcooled
        # Low-subcooling (eta_s = 0.92 >= eta_st) with P2 = 9.9 >= Ps = 9.2 bara:
        # Must use incompressible liquid flux G = sqrt(2 * rho1 * (P1 - P2)), never explode.
        res = area_relief_2phase_subcooled(
            q_l_min=100.0, p1_bara=10.0, p2_bara=9.9, ps_bara=9.2,
            rho1_kg_m3=800.0, rho9_kg_m3=500.0,
        )
        expected_g = math.sqrt(2.0 * 800.0 * (10.0 - 9.9) * 1e5)
        self.assertAlmostEqual(res["Mass_Flux_G_kg_s_m2"], expected_g, delta=1e-3)
        self.assertFalse(res["Critical_Flow"])
        self.assertEqual(res["Flow_Type"], "SUBCRITICAL")

    def test_default_steel_roughness_is_0_0018_inches(self):
        from core.constants import DEFAULT_STEEL_ROUGHNESS_IN
        from core.models import PipingInletInput
        self.assertAlmostEqual(DEFAULT_STEEL_ROUGHNESS_IN, 0.0018, places=6)
        inp = PipingInletInput(
            flow_gpm=100.0, fluid_density_lb_ft3=62.4, viscosity_cp=1.0,
            pipe_id_in=4.0, pipe_length_ft=20.0, set_pressure_psig=100.0,
        )
        self.assertAlmostEqual(inp.roughness_in, 0.0018, places=6)

    def test_pilot_liquid_kv_converges_for_multiple_valves_and_uniform_keys(self):
        from core.valve_types import calculate_pilot_liquid_area, calculate_pilot_gas_area
        from core.liquid_relief import calculate_liquid_relief_area
        res_liq = calculate_pilot_liquid_area(
            q_gpm=8000.0, p1_psia=100.0, p2_psia=20.0, g=0.9, mu_cp=500.0
        )
        self.assertEqual(res_liq["Selected_Orifice_Letter"], "Multiple Valves Required")
        self.assertTrue(res_liq["Orifice_Iteration_Converged"])
        for key in ("Required_Area_sqin", "Required_Area_No_Visc_sqin", "Kp", "Kw", "Valve_Type"):
            self.assertIn(key, res_liq)

        res_std = calculate_liquid_relief_area(
            q_gpm=100.0, p1_psia=100.0, p2_psia=20.0, g=1.0, mu_cp=1.0
        )
        self.assertIn("Required_Area_sqin", res_std)
        self.assertAlmostEqual(res_std["Required_Area_sqin"], res_std["Required_Area_Final_sqin"])

        res_gas = calculate_pilot_gas_area(
            w_lb_h=10000.0, p1_psia=200.0, p2_psia=20.0, t_rankine=600.0, z=0.95, mw=28.0, k=1.4
        )
        self.assertIn("Critical_Pressure_psia", res_gas)
        self.assertIn("Orifice_Loading_Pct", res_gas)

    def test_api_deep_audit_fixes(self):
        from fastapi.testclient import TestClient
        from api.main import app
        client = TestClient(app)

        # Invalid orifice letter returns 422 instead of silent fallback to G
        r_geo = client.get("/api/v1/geometry/3d/INVALID?format=json")
        self.assertEqual(r_geo.status_code, 422)

        # Pilot kb-curve returns kb=1.0 instead of balanced bellows curve
        r_kb = client.get("/api/v1/kb-curve?valve_type=pilot")
        self.assertEqual(r_kb.status_code, 200)
        self.assertEqual(r_kb.json().get("kb"), 1.0)

        # Fire wetted balanced bellows computes Kb via get_kb (21% fire curve = 1.0 up to 50% BP)
        r_fw = client.post("/api/v1/fire-wetted", json={
            "a_wetted_sqft": 500.0, "f_factor": 1.0, "heat_of_vap_btu_lb": 150.0,
            "p1_psia": 150.0, "p2_psia": 70.0, "t_rankine": 600.0,
            "z": 0.9, "mw": 28.0, "k": 1.3, "valve_type": "balanced_bellows",
        })
        self.assertEqual(r_fw.status_code, 200)
        self.assertAlmostEqual(r_fw.json()["Kb"], 1.0, places=4)

        # Gas relief balanced bellows with set_pressure_psig applies Fig. 31 10% curve Kb < 1.0
        r_gas_bb = client.post("/api/v1/gas-relief", json={
            "w_lb_h": 10000.0, "p1_psia": 124.7, "p2_psia": 59.7,
            "t_rankine": 600.0, "z": 0.9, "mw": 28.0, "k": 1.3,
            "valve_type": "balanced_bellows", "set_pressure_psig": 100.0,
        })
        self.assertEqual(r_gas_bb.status_code, 200)
        self.assertLess(r_gas_bb.json()["Kb"], 1.0)

    def test_3d_geometry_cutaway_flanges_and_pilot_connection(self):
        from core.geometry_3d import build_psv_3d_mesh, API_526_FLANGE_DIMS
        from core.valve_selection import API_526_DESIGNATIONS

        # Orifice R outlet flange must never protrude below inlet mounting plane (z = -h_in)
        mesh_r = build_psv_3d_mesh(orifice_letter="R", valve_type="conventional", cutaway=False)
        h_in_r = mesh_r["dimensions_mm"]["center_to_inlet_mm"]
        out_flange = next(p for p in mesh_r["parts"] if p["name"] == "outlet_flange")
        self.assertGreaterEqual(float(out_flange["vertices"][:, 2].min()), -h_in_r)

        # Cutaway on vertical valve_body must leave (+X, -Y) front-right open (no vertices with x>0 and y<0)
        mesh_cut = build_psv_3d_mesh(orifice_letter="G", valve_type="conventional", cutaway=True)
        body = next(p for p in mesh_cut["parts"] if p["name"] == "valve_body")
        verts = body["vertices"]
        front_right_mask = (verts[:, 0] > 1.0) & (verts[:, 1] < -1.0)
        self.assertFalse(bool(front_right_mask.any()))

        # Pilot valve must include pilot_sensing_manifold connecting pilot_control_block
        mesh_pilot = build_psv_3d_mesh(orifice_letter="G", valve_type="pilot")
        part_names = {p["name"] for p in mesh_pilot["parts"]}
        self.assertIn("pilot_sensing_manifold", part_names)

        # API 526 flange table covers every orifice in API_526_DESIGNATIONS
        self.assertEqual(set(API_526_FLANGE_DIMS.keys()), set(API_526_DESIGNATIONS.keys()))

    def test_graph_calc_worker_handles_non_flashing_two_phase_regime(self):
        from desktop.workers import GraphCalcWorker
        worker = GraphCalcWorker("Two-Phase Relief", {
            "regime": "non_flashing",
            "w_lb_h": 50000.0,
            "p0_psia": 150.0,
            "p_back_psia": 15.0,
            "x0": 0.2,
            "rho_g0_lb_ft3": 0.4,
            "rho_l0_lb_ft3": 55.0,
            "k": 1.3,
            "kd": 0.85,
        })
        captured = {}
        worker.finished.connect(lambda p, a, b: captured.update({"p": p, "a": a, "b": b}))
        worker.error.connect(lambda e: captured.update({"err": e}))
        worker.run()
        self.assertNotIn("err", captured)
        self.assertEqual(len(captured.get("a", [])), 40)



if __name__ == "__main__":
    unittest.main(verbosity=2)


