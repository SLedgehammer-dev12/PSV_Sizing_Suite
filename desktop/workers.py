import os
import re
import tempfile

from PyQt5.QtCore import QThread, pyqtSignal
from core.updater import (
    ALLOWED_DOWNLOAD_HOSTS,
    UpdateError,
    download_asset_to_file,
    fetch_release_json,
    is_allowed_url,
    resolve_expected_sha256,
    verify_downloaded_asset,
)
from core.liquid_relief import calculate_liquid_relief_area
from core.gas_relief import calculate_gas_relief_area
from core.two_phase import (
    calculate_two_phase_area,
    calculate_omega_flashing,
    calculate_two_phase_non_flashing_area,
    calculate_two_phase_close_boiling_area,
    calculate_two_phase_non_condensable_area,
)
from core.advanced_sizing import calculate_subcooled_flashing_area_usc
from core.fire_scenarios import calculate_fire_wetted_load, calculate_fire_unwetted_area
from core.thermal_expansion import calculate_thermal_expansion_load
from core.valve_selection import select_orifice, check_bellows_low_set_pressure
from core.valve_types import KD_GAS as PILOT_KD_GAS, calculate_pilot_gas_area, calculate_pilot_liquid_area
from core.kb_coefficient import get_kb, get_backpressure_percent, check_backpressure_limit
from core.direct_integration import calculate_direct_integration_area
from core.thermo_props import calculate_mixture_properties_detailed, COOLPROP_AVAILABLE
from core.unit_converter import (
    kg_h_to_lb_h, kg_s_to_lb_h, actual_m3_h_to_lb_h, sm3_h_to_lb_h, nm3_h_to_lb_h,
)
from core.constants import PRELIM_KD_GAS, PRELIM_KD_LIQUID, ATMOSPHERIC_PSIA, COOLPROP_REF_TEMP_K, COOLPROP_REF_PRESSURE_PA


class UpdateCheckWorker(QThread):
    finished = pyqtSignal(dict)
    error = pyqtSignal(str)

    def __init__(self, url, headers=None, timeout=15):
        super().__init__()
        self.url = url
        self.headers = headers or {"Accept": "application/vnd.github+json"}
        self.timeout = timeout

    def run(self):
        try:
            data = fetch_release_json(
                self.url,
                headers=self.headers,
                timeout=self.timeout,
            )
            self.finished.emit(data)
        except UpdateError as e:
            self.error.emit(str(e))
        except Exception as e:
            self.error.emit(f"Guncelleme kontrolu sirasinda hata: {str(e)}")


class UpdateDownloadWorker(QThread):
    progress = pyqtSignal(int, int, str)
    finished = pyqtSignal(str)
    error = pyqtSignal(str)

    def __init__(self, url, expected_sha256=None, dest_dir=None):
        super().__init__()
        self.url = url
        self.expected_sha256 = expected_sha256
        self.dest_dir = dest_dir
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    ALLOWED_HOSTS = ALLOWED_DOWNLOAD_HOSTS

    def run(self):
        tmp_path = None
        try:
            if not is_allowed_url(self.url):
                self.error.emit("Guvenlik: yalnizca HTTPS GitHub indirme baglantilari kabul edilir.")
                return

            expected_sha = resolve_expected_sha256(
                self.url,
                api_digest=self.expected_sha256,
            )

            parsed = os.path.basename((self.url or "").split("?", 1)[0].rstrip("/"))
            raw_name = parsed or "update_asset.bin"
            filename = re.sub(r"[^A-Za-z0-9._-]", "_", raw_name)
            if self.dest_dir:
                dest = self.dest_dir
                os.makedirs(dest, exist_ok=True)
            else:
                dest = tempfile.mkdtemp(prefix="psv_upd_")
                if os.name != "nt":
                    os.chmod(dest, 0o700)
            tmp_path = os.path.join(dest, filename)

            download_asset_to_file(
                self.url,
                tmp_path,
                progress_cb=self.progress.emit,
                cancel_cb=lambda: self._cancelled,
            )
            verify_downloaded_asset(
                tmp_path,
                self.url,
                api_digest=expected_sha,
            )
            self.finished.emit(tmp_path)
        except UpdateError as e:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
            self.error.emit(str(e))
        except Exception as e:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
            self.error.emit(f"Indirme sirasinda hata: {str(e)}")


class LiquidCalcWorker(QThread):
    finished = pyqtSignal(dict)
    error = pyqtSignal(str)

    def __init__(self, inputs):
        super().__init__()
        self.inputs = inputs

    def run(self):
        try:
            valve_type = self.inputs.get('valve_type', 'conventional')

            if valve_type == 'pilot':
                res = calculate_pilot_liquid_area(
                    q_gpm=self.inputs['q_gpm'],
                    p1_psia=self.inputs['p1_psia'],
                    p2_psia=self.inputs['p2_psia'],
                    g=self.inputs['g'],
                    mu_cp=self.inputs['mu_cp'],
                    kc=self.inputs.get('kc', 1.0),
                    num_valves=self.inputs.get('num_valves', 1),
                )
            else:
                res = calculate_liquid_relief_area(
                    q_gpm=self.inputs['q_gpm'],
                    p1_psia=self.inputs['p1_psia'],
                    p2_psia=self.inputs['p2_psia'],
                    g=self.inputs['g'],
                    mu_cp=self.inputs['mu_cp'],
                    kd=PRELIM_KD_LIQUID,
                    kc=self.inputs.get('kc', 1.0),
                    num_valves=self.inputs.get('num_valves', 1),
                    valve_type=valve_type,
                    overpressure_pct=self.inputs.get('overpressure_pct', 10.0),
                )
            eff_set_psig = self.inputs.get('set_pressure_psig')
            if not eff_set_psig or eff_set_psig <= 0:
                op_pct = self.inputs.get('overpressure_pct', 10.0)
                eff_set_psig = max(self.inputs['p1_psia'] - ATMOSPHERIC_PSIA, 0.0) / (1.0 + op_pct / 100.0)
            bellows_warn = check_bellows_low_set_pressure(valve_type, eff_set_psig)
            if bellows_warn:
                res.setdefault('Warnings', []).append(bellows_warn)
            self.finished.emit(res)
        except Exception as e:
            self.error.emit(str(e))

class GasCalcWorker(QThread):
    finished = pyqtSignal(dict)
    error = pyqtSignal(str)

    def __init__(self, inputs):
        super().__init__()
        self.inputs = inputs

    def run(self):
        try:
            valve_type = self.inputs.get('valve_type', 'conventional')
            overpressure_pct = self.inputs.get('overpressure_pct', 10.0)
            p1_psia = self.inputs['p1_psia']
            p2_psia = self.inputs['p2_psia']
            t_rankine = self.inputs['t_rankine']
            comp = self.inputs.get('composition') or None
            eos = self.inputs.get('eos', 'HEOS')
            fraction_type = self.inputs.get('fraction_type', 'mole')
            sizing_method = self.inputs.get('sizing_method', 'API 520 Gas')

            extra_warnings = []
            computed_props = None
            z = self.inputs.get('z')
            mw = self.inputs.get('mw')
            k = self.inputs.get('k')

            if comp:
                props = calculate_mixture_properties_detailed(
                    comp, t_rankine, p1_psia, fraction_type=fraction_type, eos=eos
                )
                z = props['Z']
                mw = props['MW']
                k = props['k']
                computed_props = props
                if props.get('k_divergence_pct', 0.0) > 3.0:
                    extra_warnings.append(
                        f"EOS k divergence ({props['k_divergence_pct']:.1f}% between n_isentropic and Cp/Cv); "
                        "consider Annex B Direct Integration."
                    )

            w_lb_h = self.inputs.get('w_lb_h')
            if w_lb_h is None:
                flow_raw = self.inputs['flow_raw']
                flow_unit = self.inputs.get('flow_unit', 'kg/h')
                if flow_unit == "kg/h":
                    w_lb_h = kg_h_to_lb_h(flow_raw)
                elif flow_unit == "kg/s":
                    w_lb_h = kg_s_to_lb_h(flow_raw)
                elif flow_unit == "m3/h":
                    w_lb_h = actual_m3_h_to_lb_h(flow_raw, p1_psia, t_rankine, mw, z)
                elif flow_unit == "sm3/h":
                    w_lb_h = sm3_h_to_lb_h(flow_raw, mw)
                elif flow_unit == "Nm3/h":
                    w_lb_h = nm3_h_to_lb_h(flow_raw, mw)
                else:
                    w_lb_h = flow_raw

            if sizing_method == "API 520 Annex B Direct Integration" and comp:
                fluid_for_di = comp
                if fraction_type == "mass" and COOLPROP_AVAILABLE:
                    import CoolProp.CoolProp as CP
                    moles = {}
                    for fname, mfrac in comp.items():
                        cname = "Water" if fname == "Water (Steam)" else fname
                        mw_i = CP.PropsSI('molar_mass', 'T', COOLPROP_REF_TEMP_K, 'P', COOLPROP_REF_PRESSURE_PA, cname)
                        moles[cname] = moles.get(cname, 0.0) + float(mfrac) / mw_i
                    tot_m = sum(moles.values())
                    fluid_for_di = {fn: mv / tot_m for fn, mv in moles.items()}

                set_psig = self.inputs.get('set_pressure_psig')
                atm_psia = self.inputs.get('atm_psia', ATMOSPHERIC_PSIA)
                kb = 1.0
                if valve_type == 'balanced_bellows':
                    if not set_psig or set_psig <= 0:
                        p1_gauge = max(p1_psia - atm_psia, 0.0)
                        set_psig = p1_gauge / (1.0 + overpressure_pct / 100.0)
                    kb = get_kb(p2_psia, set_psig, valve_type, overpressure_pct, atm_psia)
                res = calculate_direct_integration_area(
                    fluid=fluid_for_di,
                    w_lb_h=w_lb_h,
                    p1_psia=p1_psia,
                    p2_psia=p2_psia,
                    t1_rankine=t_rankine,
                    kd=PILOT_KD_GAS if valve_type == 'pilot' else PRELIM_KD_GAS,
                    kb=kb,
                    kc=self.inputs.get('kc', 1.0),
                    num_valves=self.inputs.get('num_valves', 1),
                    eos=eos,
                )
            elif valve_type == 'pilot':
                res = calculate_pilot_gas_area(
                    w_lb_h=w_lb_h,
                    p1_psia=p1_psia,
                    p2_psia=p2_psia,
                    t_rankine=t_rankine,
                    z=z,
                    mw=mw,
                    k=k,
                    kc=self.inputs.get('kc', 1.0),
                    num_valves=self.inputs.get('num_valves', 1)
                )
            else:
                set_psig = self.inputs.get('set_pressure_psig')
                atm_psia = self.inputs.get('atm_psia', ATMOSPHERIC_PSIA)
                if not set_psig or set_psig <= 0:
                    p1_gauge = max(p1_psia - atm_psia, 0.0)
                    set_psig = p1_gauge / (1.0 + overpressure_pct / 100.0)
                kb = get_kb(p2_psia, set_psig,
                           valve_type, overpressure_pct, atm_psia)
                res = calculate_gas_relief_area(
                    w_lb_h=w_lb_h,
                    p1_psia=p1_psia,
                    p2_psia=p2_psia,
                    t_rankine=t_rankine,
                    z=z,
                    mw=mw,
                    k=k,
                    kd=PRELIM_KD_GAS,
                    kb=kb,
                    kc=self.inputs.get('kc', 1.0),
                    num_valves=self.inputs.get('num_valves', 1)
                )
                bp_pct = get_backpressure_percent(p2_psia, set_psig, atm_psia)
                bp_ok, bp_msg = check_backpressure_limit(bp_pct, valve_type, overpressure_pct=overpressure_pct)
                if bp_msg:
                    res['Backpressure_Note'] = bp_msg

            if computed_props is not None:
                res['Computed_w_lb_h'] = w_lb_h
                res['Computed_Z'] = computed_props['Z']
                res['Computed_MW'] = computed_props['MW']
                res['Computed_k'] = computed_props['k']
                res['EOS_Used'] = computed_props['eos_used']
            eff_set_psig = self.inputs.get('set_pressure_psig')
            atm_psia = self.inputs.get('atm_psia', ATMOSPHERIC_PSIA)
            if not eff_set_psig or eff_set_psig <= 0:
                eff_set_psig = max(p1_psia - atm_psia, 0.0) / (1.0 + overpressure_pct / 100.0)
            bellows_warn = check_bellows_low_set_pressure(valve_type, eff_set_psig)
            if bellows_warn and bellows_warn not in extra_warnings:
                extra_warnings.append(bellows_warn)
            if extra_warnings:
                res.setdefault('Warnings', []).extend(extra_warnings)
            self.finished.emit(res)
        except Exception as e:
            self.error.emit(str(e))

class TwoPhaseCalcWorker(QThread):
    finished = pyqtSignal(dict)
    error = pyqtSignal(str)

    def __init__(self, inputs):
        super().__init__()
        self.inputs = inputs

    def run(self):
        try:
            regime = self.inputs.get('regime', 'flashing')
            kd = self.inputs.get('kd', 0.85)
            num_valves = self.inputs.get('num_valves', 1)

            if regime == 'non_flashing':
                res = calculate_two_phase_non_flashing_area(
                    w_lb_h=self.inputs['w_lb_h'],
                    p0_psia=self.inputs['p0_psia'],
                    p_back_psia=self.inputs['p_back_psia'],
                    x0=self.inputs['x0'],
                    rho_g0_lb_ft3=self.inputs['rho_g0_lb_ft3'],
                    rho_l0_lb_ft3=self.inputs['rho_l0_lb_ft3'],
                    k=self.inputs.get('k', 1.4),
                    kd=kd,
                    num_valves=num_valves,
                )
            elif regime == 'close_boiling':
                res = calculate_two_phase_close_boiling_area(
                    w_lb_h=self.inputs['w_lb_h'],
                    p0_psia=self.inputs['p0_psia'],
                    p_back_psia=self.inputs['p_back_psia'],
                    t0_rankine=self.inputs['t0_rankine'],
                    x0=self.inputs['x0'],
                    rho_v0_lb_ft3=self.inputs['rho_v0_lb_ft3'],
                    rho_l0_lb_ft3=self.inputs['rho_l0_lb_ft3'],
                    cp_l_btu_lb_r=self.inputs['cp_l_btu_lb_r'],
                    h_vl0_btu_lb=self.inputs['h_vl0_btu_lb'],
                    kd=kd,
                    num_valves=num_valves,
                )
            elif regime == 'subcooled':
                rho1 = self.inputs['rho1_lb_ft3']
                q_gpm = self.inputs['w_lb_h'] / (rho1 * 8.02083333)
                p0_psia = self.inputs['p0_psia']
                res = calculate_subcooled_flashing_area_usc(
                    q_gpm=q_gpm,
                    p1_psia=p0_psia,
                    p2_psia=self.inputs['p_back_psia'],
                    ps_psia=self.inputs['ps_psia'],
                    rho1_lb_ft3=rho1,
                    rho9_lb_ft3=self.inputs['rho9_lb_ft3'],
                    kd=kd,
                    num_valves=num_valves,
                )
                req_a = res['Required_Area_sqin']
                sel_a = res.get('Selected_Orifice_Area_sqin')
                res['Omega'] = res['Omega_s']
                res['Critical_Pressure_Ratio_hc'] = (res['Critical_Pressure_bara'] * 14.50377) / p0_psia
                res['Mass_Flux_G_lb_s_ft2'] = res['Mass_Flux_G_kg_s_m2'] * 0.204816144
                res['Orifice_Loading_Pct'] = (
                    (req_a / sel_a * 100.0)
                    if (res.get('Selected_Orifice_Letter') != 'Multiple Valves Required' and isinstance(sel_a, (int, float)))
                    else None
                )
                res['Regime'] = 'Subcooled Liquid Flashing (Annex C.2.3)'
            elif regime == 'non_condensable':
                res = calculate_two_phase_non_condensable_area(
                    w_lb_h=self.inputs['w_lb_h'],
                    p0_psia=self.inputs['p0_psia'],
                    p_back_psia=self.inputs['p_back_psia'],
                    t0_rankine=self.inputs['t0_rankine'],
                    x0=self.inputs['x0'],
                    rho_vg0_lb_ft3=self.inputs['rho_vg0_lb_ft3'],
                    rho_v0_lb_ft3=self.inputs['rho_v0_lb_ft3'],
                    rho_l0_lb_ft3=self.inputs['rho_l0_lb_ft3'],
                    cp_l_btu_lb_r=self.inputs['cp_l_btu_lb_r'],
                    h_vl0_btu_lb=self.inputs['h_vl0_btu_lb'],
                    pv0_psia=self.inputs['pv0_psia'],
                    pg0_psia=self.inputs['pg0_psia'],
                    k=self.inputs.get('k', 1.4),
                    kd=kd,
                    num_valves=num_valves,
                )
            else:
                omega = calculate_omega_flashing(self.inputs['v0'], self.inputs['v9'])
                res = calculate_two_phase_area(
                    w_lb_h=self.inputs['w_lb_h'],
                    p0_psia=self.inputs['p0_psia'],
                    p_back_psia=self.inputs['p_back_psia'],
                    v0_ft3_lb=self.inputs['v0'],
                    omega=omega,
                    kd=kd,
                    num_valves=num_valves,
                )
            self.finished.emit(res)
        except Exception as e:
            self.error.emit(str(e))

class FireWettedWorker(QThread):
    finished = pyqtSignal(dict)
    error = pyqtSignal(str)

    def __init__(self, inputs):
        super().__init__()
        self.inputs = inputs

    def run(self):
        try:
    
            w_lb_h, q_btu_h = calculate_fire_wetted_load(
                a_wetted_sqft=self.inputs['a_wetted'],
                f_factor=self.inputs['f_factor'],
                heat_of_vap_btu_lb=self.inputs['h_vap'],
                adequate_drainage=self.inputs.get('adequate_drainage', False),
            )
            valve_type = self.inputs.get('valve_type', 'conventional')
            if valve_type == 'pilot':
                res = calculate_pilot_gas_area(
                    w_lb_h=w_lb_h,
                    p1_psia=self.inputs['p1_psia'],
                    p2_psia=self.inputs.get('p2_psia', ATMOSPHERIC_PSIA),
                    t_rankine=self.inputs['t_rankine'],
                    z=self.inputs['z'],
                    mw=self.inputs['mw'],
                    k=self.inputs['k'],
                    kc=self.inputs.get('kc', 1.0),
                    num_valves=self.inputs.get('num_valves', 1)
                )
            else:
                atm_psia = self.inputs.get('atm_psia', ATMOSPHERIC_PSIA)
                p2_psia = self.inputs.get('p2_psia', ATMOSPHERIC_PSIA)
                overpressure_pct = self.inputs.get('overpressure_pct', 21.0)
                set_psig = self.inputs.get('set_pressure_psig')
                if not set_psig or set_psig <= 0:
                    p1_gauge = max(self.inputs['p1_psia'] - atm_psia, 0.0)
                    set_psig = p1_gauge / (1.0 + overpressure_pct / 100.0)
                res = calculate_gas_relief_area(
                    w_lb_h=w_lb_h,
                    p1_psia=self.inputs['p1_psia'],
                    p2_psia=p2_psia,
                    t_rankine=self.inputs['t_rankine'],
                    z=self.inputs['z'],
                    mw=self.inputs['mw'],
                    k=self.inputs['k'],
                    kd=PRELIM_KD_GAS,
                    kb=get_kb(p2_psia, set_psig, valve_type, overpressure_pct, atm_psia),
                    kc=self.inputs.get('kc', 1.0),
                    num_valves=self.inputs.get('num_valves', 1)
                )
            res['Relief_Load_lb_h'] = w_lb_h
            res['Heat_Absorption_Btu_h'] = q_btu_h
            self.finished.emit(res)
        except Exception as e:
            self.error.emit(str(e))

class FireUnwettedWorker(QThread):
    finished = pyqtSignal(dict)
    error = pyqtSignal(str)

    def __init__(self, inputs):
        super().__init__()
        self.inputs = inputs

    def run(self):
        try:
    
            a_req, f_prime = calculate_fire_unwetted_area(
                a_exposed_sqft=self.inputs['a_exposed'],
                p1_psia=self.inputs['p1_psia'],
                t_gas_rankine=self.inputs['t_gas'],
                t_wall_rankine=self.inputs['t_wall'],
                k=self.inputs['k']
            )
            letter, selected_area = select_orifice(a_req)
            loading_pct = (
                (a_req / selected_area) * 100.0
                if (letter != "Multiple Valves Required" and isinstance(selected_area, (int, float)) and selected_area > 0)
                else None
            )
            res = {
                'F_Prime': f_prime,
                'Required_Area_sqin': a_req,
                'Selected_Orifice_Letter': letter,
                'Selected_Orifice_Area_sqin': selected_area,
                'Orifice_Loading_Pct': loading_pct,
            }
            self.finished.emit(res)
        except Exception as e:
            self.error.emit(str(e))

class ThermalWorker(QThread):
    finished = pyqtSignal(dict)
    error = pyqtSignal(str)

    def __init__(self, inputs):
        super().__init__()
        self.inputs = inputs

    def run(self):
        try:
    
            q_gpm = calculate_thermal_expansion_load(
                b_expansion_coeff=self.inputs['b'],
                h_heat_transfer_btu_h=self.inputs['h_btu'],
                g_specific_gravity=self.inputs['g'],
                c_specific_heat=self.inputs['c']
            )
            valve_type = self.inputs.get('valve_type', 'conventional')
            if valve_type == 'pilot':
                res = calculate_pilot_liquid_area(
                    q_gpm=q_gpm,
                    p1_psia=self.inputs['p1_psia'],
                    p2_psia=self.inputs['p2_psia'],
                    g=self.inputs['g'],
                    mu_cp=self.inputs['mu_cp'],
                    kc=self.inputs.get('kc', 1.0),
                    num_valves=self.inputs.get('num_valves', 1),
                )
            else:
                res = calculate_liquid_relief_area(
                    q_gpm=q_gpm,
                    p1_psia=self.inputs['p1_psia'],
                    p2_psia=self.inputs['p2_psia'],
                    g=self.inputs['g'],
                    mu_cp=self.inputs['mu_cp'],
                    kc=self.inputs.get('kc', 1.0),
                    valve_type=valve_type,
                    num_valves=self.inputs.get('num_valves', 1),
                    overpressure_pct=self.inputs.get('overpressure_pct', 10.0),
                )
            res['Relief_Load_gpm'] = q_gpm
            self.finished.emit(res)
        except Exception as e:
            self.error.emit(str(e))


class GraphCalcWorker(QThread):
    finished = pyqtSignal(list, list, float)
    error = pyqtSignal(str)

    def __init__(self, tab_name, inputs):
        super().__init__()
        self.tab_name = tab_name
        self.inputs = inputs

    def run(self):
        import numpy as np
        try:
            base_p1 = self.inputs.get('p1_psia') or self.inputs.get('p0_psia')
            if not base_p1:
                self.error.emit("No pressure value found.")
                return

            p_back = self.inputs.get('p2_psia') or self.inputs.get('p_back_psia') or 0.0
            p_min = max(base_p1 * 0.5, p_back * 1.05 + 0.1)
            if p_min >= base_p1:
                p_min = (base_p1 + p_back) / 2.0 if base_p1 > p_back else base_p1 * 0.95
            p_max = base_p1 * 1.5
            p_vals = np.linspace(p_min, p_max, 40)
            a_vals = []


            for p in p_vals:
                temp_inputs = self.inputs.copy()
                vtype = temp_inputs.get('valve_type', 'conventional')
                kc = temp_inputs.get('kc', 1.0)
                num_v = temp_inputs.get('num_valves', 1)
                default_op = 21.0 if "Fire (Wetted)" in self.tab_name else 10.0
                op_pct = temp_inputs.get('overpressure_pct', default_op)

                if "Liquid" in self.tab_name:
                    if vtype == 'pilot':
                        res = calculate_pilot_liquid_area(
                            temp_inputs['q_gpm'], p, temp_inputs['p2_psia'],
                            temp_inputs['g'], temp_inputs['mu_cp'],
                            kc=kc, num_valves=num_v,
                        )
                        a_vals.append(res['Required_Area_sqin'])
                    else:
                        res = calculate_liquid_relief_area(
                            temp_inputs['q_gpm'], p, temp_inputs['p2_psia'],
                            temp_inputs['g'], temp_inputs['mu_cp'],
                            kd=PRELIM_KD_LIQUID, kc=kc, num_valves=num_v,
                            valve_type=vtype, overpressure_pct=op_pct,
                        )
                        a_vals.append(res['Required_Area_Final_sqin'])
                elif "Gas" in self.tab_name or "Fire (Wetted)" in self.tab_name:
                    if "Fire (Wetted)" in self.tab_name:
                        w_lb_h, _ = calculate_fire_wetted_load(
                            temp_inputs['a_wetted'], temp_inputs['f_factor'],
                            temp_inputs['h_vap'],
                            adequate_drainage=temp_inputs.get('adequate_drainage', False),
                        )
                    else:
                        w_lb_h = temp_inputs['w_lb_h']
                    p2_psia = temp_inputs.get('p2_psia', ATMOSPHERIC_PSIA)
                    sizing_method = temp_inputs.get('sizing_method', '')
                    if "Annex B" in sizing_method and temp_inputs.get('composition'):
                        atm_psia = temp_inputs.get('atm_psia', ATMOSPHERIC_PSIA)
                        set_psig = temp_inputs.get('set_pressure_psig')
                        if not set_psig or set_psig <= 0:
                            set_psig = max(p - atm_psia, 0.0) / (1.0 + op_pct / 100.0)
                        kb_annex = 1.0 if vtype == 'pilot' else get_kb(p2_psia, set_psig, vtype, op_pct, atm_psia)
                        kd_annex = PILOT_KD_GAS if vtype == 'pilot' else PRELIM_KD_GAS
                        res = calculate_direct_integration_area(
                            composition=temp_inputs['composition'],
                            w_lb_h=w_lb_h,
                            p1_psia=p,
                            p2_psia=p2_psia,
                            t1_rankine=temp_inputs['t_rankine'],
                            kd=kd_annex,
                            kb=kb_annex,
                            kc=kc,
                            num_valves=num_v,
                            fraction_type=temp_inputs.get('fraction_type', 'mole'),
                            eos=temp_inputs.get('eos', 'HEOS'),
                        )
                    elif vtype == 'pilot':
                        res = calculate_pilot_gas_area(
                            w_lb_h, p, p2_psia, temp_inputs['t_rankine'],
                            temp_inputs['z'], temp_inputs['mw'], temp_inputs['k'],
                            kc=kc, num_valves=num_v,
                        )
                    else:
                        atm_psia = temp_inputs.get('atm_psia', ATMOSPHERIC_PSIA)
                        set_psig = temp_inputs.get('set_pressure_psig')
                        if not set_psig or set_psig <= 0:
                            set_psig = max(p - atm_psia, 0.0) / (1.0 + op_pct / 100.0)
                        kb = get_kb(p2_psia, set_psig, vtype, op_pct, atm_psia)
                        res = calculate_gas_relief_area(
                            w_lb_h, p, p2_psia, temp_inputs['t_rankine'],
                            temp_inputs['z'], temp_inputs['mw'], temp_inputs['k'],
                            kd=PRELIM_KD_GAS, kb=kb, kc=kc, num_valves=num_v,
                        )
                    a_vals.append(res['Required_Area_sqin'])
                elif "Two-Phase" in self.tab_name:
                    regime = temp_inputs.get('regime', 'flashing')
                    kd_tp = temp_inputs.get('kd', 0.85)
                    p_back = temp_inputs['p_back_psia']
                    if regime == 'non_flashing':
                        res = calculate_two_phase_non_flashing_area(
                            w_lb_h=temp_inputs['w_lb_h'], p0_psia=p, p_back_psia=p_back,
                            x0=temp_inputs['x0'],
                            rho_g0_lb_ft3=temp_inputs['rho_g0_lb_ft3'],
                            rho_l0_lb_ft3=temp_inputs['rho_l0_lb_ft3'],
                            k=temp_inputs.get('k', 1.4),
                            kd=kd_tp, num_valves=num_v,
                        )
                    elif regime == 'close_boiling':
                        res = calculate_two_phase_close_boiling_area(
                            w_lb_h=temp_inputs['w_lb_h'], p0_psia=p, p_back_psia=p_back,
                            t0_rankine=temp_inputs['t0_rankine'], x0=temp_inputs['x0'],
                            rho_v0_lb_ft3=temp_inputs['rho_v0_lb_ft3'],
                            rho_l0_lb_ft3=temp_inputs['rho_l0_lb_ft3'],
                            cp_l_btu_lb_r=temp_inputs['cp_l_btu_lb_r'],
                            h_vl0_btu_lb=temp_inputs['h_vl0_btu_lb'],
                            kd=kd_tp, num_valves=num_v,
                        )
                    elif regime == 'subcooled':
                        rho1 = temp_inputs['rho1_lb_ft3']
                        q_gpm = temp_inputs.get('q_gpm') or (temp_inputs['w_lb_h'] / (rho1 * 8.02083333))
                        res = calculate_subcooled_flashing_area_usc(
                            q_gpm=q_gpm, p1_psia=p, p2_psia=p_back,
                            ps_psia=temp_inputs['ps_psia'],
                            rho1_lb_ft3=rho1,
                            rho9_lb_ft3=temp_inputs['rho9_lb_ft3'],
                            kd=kd_tp, kc=kc, num_valves=num_v,
                        )
                    elif regime == 'non_condensable':
                        res = calculate_two_phase_non_condensable_area(
                            w_lb_h=temp_inputs['w_lb_h'], p0_psia=p, p_back_psia=p_back,
                            t0_rankine=temp_inputs['t0_rankine'], x0=temp_inputs['x0'],
                            rho_vg0_lb_ft3=temp_inputs['rho_vg0_lb_ft3'],
                            rho_v0_lb_ft3=temp_inputs['rho_v0_lb_ft3'],
                            rho_l0_lb_ft3=temp_inputs['rho_l0_lb_ft3'],
                            cp_l_btu_lb_r=temp_inputs['cp_l_btu_lb_r'],
                            h_vl0_btu_lb=temp_inputs['h_vl0_btu_lb'],
                            pv0_psia=temp_inputs['pv0_psia'],
                            pg0_psia=temp_inputs['pg0_psia'],
                            k=temp_inputs.get('k', 1.4),
                            kd=kd_tp, num_valves=num_v,
                        )
                    else:
                        omega = calculate_omega_flashing(temp_inputs['v0'], temp_inputs['v9'])
                        res = calculate_two_phase_area(
                            temp_inputs['w_lb_h'], p, p_back,
                            temp_inputs['v0'], omega, kd_tp,
                            kc=kc, num_valves=num_v,
                        )
                    a_vals.append(res['Required_Area_sqin'])
                elif "Fire (Unwetted)" in self.tab_name:
                    a_req, _ = calculate_fire_unwetted_area(
                        temp_inputs['a_exposed'], p, temp_inputs['t_gas'],
                        temp_inputs['t_wall'], temp_inputs['k'],
                    )
                    a_vals.append(a_req)
                elif "Thermal" in self.tab_name:
                    q_gpm = calculate_thermal_expansion_load(
                        temp_inputs['b'], temp_inputs['h_btu'],
                        temp_inputs['g'], temp_inputs['c'],
                    )
                    if vtype == 'pilot':
                        res = calculate_pilot_liquid_area(
                            q_gpm, p, temp_inputs['p2_psia'],
                            temp_inputs['g'], temp_inputs['mu_cp'],
                            kc=kc, num_valves=num_v,
                        )
                        a_vals.append(res['Required_Area_sqin'])
                    else:
                        res = calculate_liquid_relief_area(
                            q_gpm, p, temp_inputs['p2_psia'],
                            temp_inputs['g'], temp_inputs['mu_cp'],
                            kc=kc, valve_type=vtype, num_valves=num_v,
                            overpressure_pct=op_pct,
                        )
                        a_vals.append(res['Required_Area_Final_sqin'])

            self.finished.emit(p_vals.tolist(), a_vals, base_p1)
        except Exception as e:
            self.error.emit(str(e))
