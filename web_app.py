import streamlit as st
import html
import urllib.parse

from core.liquid_relief import calculate_liquid_relief_area
from core.gas_relief import calculate_gas_relief_area
from core.two_phase import calculate_two_phase_area, calculate_omega_flashing
from core.fire_scenarios import calculate_fire_wetted_load, calculate_fire_unwetted_area
from core.thermal_expansion import calculate_thermal_expansion_load
from core.valve_types import calculate_pilot_liquid_area, calculate_pilot_gas_area
from core.constants import PRELIM_KD_LIQUID, PRELIM_KD_GAS, ATMOSPHERIC_PSIA
from core.kb_coefficient import get_kb
from core.geometry_3d import build_psv_3d_mesh, export_stl_bytes
from core.self_test import run_benchmark_suite
from core.vendor_catalog import get_vendor_valves
from core.unit_converter import (
    barg_to_psia, bara_to_psia, kg_h_to_lb_h, lb_h_to_kg_h,
    m3_h_to_gpm, gpm_to_m3_h, c_to_rankine, m3_kg_to_ft3_lb,
    sqft_to_m2, m2_to_sqft, kw_to_btu_h, kcal_h_to_btu_h,
    kcal_kg_to_btu_lb
)
from core import __version_tag__
from desktop.auth import check_login, must_change_password, change_password, get_lockout_remaining



def render_vendor_table(valves):
    """Render vendor rows with browser-side confirmation before opening links."""
    screening = sum(1 for v in valves if v.get("verification_status") == "screening")
    if screening:
        st.warning(
            f"{screening} kayit tarama amacli (screening) placeholder'dir. "
            "Nihai vana secimi icin uretici sertifikali kapasite, malzeme ve "
            "basinc sinifi dogrulanmalidir."
        )
    columns = [
        ("manufacturer", "Üretici"),
        ("series", "Seri"),
        ("model_code", "Model Kodu"),
        ("design_type", "Dizayn"),
        ("inlet_outlet_size_in", "Giriş/Çıkış Çapı"),
        ("actual_area_mm2", "Gerçek Alan (mm²)"),
        ("verification_status", "Kaynak Durumu"),
    ]

    rows = []
    for valve in valves:
        cells = []
        for key, _ in columns:
            value = valve.get(key, "")
            cells.append(f"<td>{html.escape(str(value))}</td>")

        website = str(valve.get("website", "")).strip()
        parsed_url = urllib.parse.urlparse(website) if website else None
        if parsed_url and parsed_url.scheme in ("http", "https") and parsed_url.netloc:
            link = (
                f'<a href="{html.escape(website, quote=True)}" target="_blank" '
                f'rel="noopener noreferrer">Sayfayi ac</a>'
            )
        else:
            link = '<span class="muted">Web sitesi yok</span>'

        cells.append(f"<td>{link}</td>")
        rows.append(f"<tr>{''.join(cells)}</tr>")

    headers = "".join(f"<th>{label}</th>" for _, label in columns) + "<th>Üretici Sayfası</th>"
    table_html = f"""
    <style>
      .vendor-table {{
        border-collapse: collapse;
        width: 100%;
        font-size: 0.92rem;
      }}
      .vendor-table th, .vendor-table td {{
        border: 1px solid #d9dee7;
        padding: 0.45rem 0.55rem;
        text-align: left;
        vertical-align: top;
      }}
      .vendor-table th {{
        background: #f4f6fa;
        font-weight: 600;
      }}
      .vendor-table a {{
        color: #0b66c3;
        font-weight: 600;
        text-decoration: none;
      }}
      .vendor-table a:hover {{
        text-decoration: underline;
      }}
      .vendor-table .muted {{
        color: #667085;
      }}
    </style>
    <table class="vendor-table">
      <thead><tr>{headers}</tr></thead>
      <tbody>{''.join(rows)}</tbody>
    </table>
    """
    st.markdown(table_html, unsafe_allow_html=True)


def render_stl_download(letter, valve_type="conventional"):
    """Offer parametric 3D STL CAD download for valid API 526 orifice letters."""
    clean_letter = str(letter or "").strip()
    if len(clean_letter) <= 2 and clean_letter not in ("", "-"):
        stl_bytes = export_stl_bytes(build_psv_3d_mesh(clean_letter, valve_type=valve_type))
        st.download_button(
            label=f"3D STL Indir (Orifis {clean_letter})",
            data=stl_bytes,
            file_name=f"PSV_{clean_letter}_{valve_type}.stl",
            mime="application/octet-stream",
        )


def display_results(res, area_key='Required_Area_Final_sqin'):
    st.markdown("### Sonuçlar")

    # Check for engineering warnings
    warnings = []
    if res.get('Orifice_Iteration_Converged') is False:
        warnings.append(
            "Viskoz sivi orifis secimi maksimum iterasyonda yakinsamadi "
            "(orifis boyutlari arasinda salinim olustu). Muhendislik incelemesi gereklidir."
        )
    if res.get('Re_Below_80'):
        warnings.append(
            "Reynolds sayisi < 80; API 520 Eq 34 gecerlilik siniri asildi."
        )
    raw_warnings = res.get('Warnings')
    if isinstance(raw_warnings, list):
        for w in raw_warnings:
            warnings.append(str(w))

    for warn_msg in warnings:
        st.warning(f"UYARI: {warn_msg}")

    letter = res.get('Selected_Orifice_Letter', '-')
    if "Multiple" in str(letter):
        st.error("DIKKAT: 'T' Orifisini asti! Lutfen Paralel Vana Sayisini artirin.")

    res_col1, res_col2, res_col3 = st.columns(3)
    req_area = res.get(area_key, res.get('Required_Area_sqin', 0))
    res_col1.metric("Gerekli Alan (sq.inch)", f"{req_area:.4f}")
    sel_area = res.get('Selected_Orifice_Area_sqin', 0)
    if isinstance(sel_area, (int, float)):
        res_col2.metric("Seçilen Orifis", f"{letter} ({sel_area:.4f} sq.in)")
    else:
        res_col2.metric("Seçilen Orifis", letter)

    loading = res.get('Orifice_Loading_Pct')
    if isinstance(loading, (int, float)):
        res_col3.metric("Orifis Yükü (Loading)", f"%{loading:.1f}")
    elif 'Reynolds_Number' in res and isinstance(res['Reynolds_Number'], (int, float)):
        res_col3.metric("Reynolds Sayısı (Re)", f"{res['Reynolds_Number']:.1f}")

    return letter


st.set_page_config(page_title=f"PSV Sizing Suite {__version_tag__}", layout="wide")
st.markdown(
    """
    <style>
      .stApp { background-color: #F8FAFC; color: #0F172A; }
      section[data-testid="stSidebar"] { background-color: #FFFFFF; border-right: 1px solid #E2E8F0; }
      div.stButton > button[kind="primary"] {
        background-color: #1E3A5F; border-color: #1E3A5F; color: #FFFFFF; font-weight: 600;
      }
      div.stButton > button[kind="primary"]:hover {
        background-color: #162D4A; border-color: #162D4A;
      }
      div[data-testid="stMetric"] {
        background-color: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 6px; padding: 10px 14px;
        font-variant-numeric: tabular-nums;
      }
    </style>
    """,
    unsafe_allow_html=True,
)

if "authenticated" not in st.session_state:
    st.session_state.authenticated = False

if not st.session_state.authenticated:
    st.title(f"PSV Sizing Suite {__version_tag__} - Giris")
    col1, col2 = st.columns([1, 2])
    with col1:
        username = st.text_input("Kullanici Adi")
        password = st.text_input("Sifre", type="password")
        if st.button("Giris Yap", type="primary"):
            if check_login(username, password):
                st.session_state.authenticated = True
                st.session_state.role = username
                st.session_state.force_change = must_change_password(username)
                st.rerun()
            else:
                remaining = get_lockout_remaining(username)
                if remaining > 0:
                    st.error(f"Hesap gecici olarak kilitlendi. {remaining} saniye sonra tekrar deneyin.")
                else:
                    st.error("Hatali kullanici adi veya sifre!")
    st.stop()

if st.session_state.get("force_change", False):
    st.warning("Varsayilan parola ile giris yapildi. Devam etmek icin parolanizi degistirin.")
    new_pw = st.text_input("Yeni Sifre (en az 8 karakter)", type="password")
    new_pw2 = st.text_input("Yeni Sifre Tekrar", type="password")
    if st.button("Parolayi Degistir", type="primary"):
        if len(new_pw) < 8:
            st.error("Parola en az 8 karakter olmalidir.")
        elif new_pw != new_pw2:
            st.error("Parolalar eslesmiyor.")
        else:
            try:
                change_password(st.session_state.role, new_pw)
                st.session_state.force_change = False
                st.success("Parola degistirildi.")
                st.rerun()
            except ValueError as e:
                st.error(str(e))
    st.stop()

if st.sidebar.button("Cikis Yap"):
    st.session_state.authenticated = False
    st.session_state.pop("role", None)
    st.session_state.pop("force_change", None)
    st.rerun()

st.sidebar.title("PSV Sizing Suite")
st.sidebar.markdown(f"Muhendislik Hesaplama Platformu ({__version_tag__})")


page = st.sidebar.radio("Modül Seçimi", [
    "1. Liquid Relief (Sıvı Tahliye)",
    "2. Gas/Vapor Relief (Gaz Tahliye)",
    "3. Two-Phase Flashing (İki Fazlı)",
    "4. Fire Wetted (Yangın Islak Yüzey)",
    "5. Fire Unwetted (Yangın Kuru Yüzey)",
    "6. Thermal Expansion (Termal Genleşme)",
    "7. Otomatik Dogrulama (Self-Test)",
    "Hakkında"
])

with st.sidebar.expander("API 520 / 521 Hizli Referans", expanded=False):
    st.caption(
        "• On Kd: Gaz=0.975, Sivi=0.65, Iki-Faz=0.85\n"
        "• Overpressure: Tek vana %10, Coklu %16, Yangin %21\n"
        "• Giris hatti kaybi <= %3 Pset (API 520 Part II)\n"
        "• Cevre faktoru F: 1.0 ciplak, 0.3 yalitimli"
    )

st.title(page)

if page == "1. Liquid Relief (Sıvı Tahliye)":
    st.markdown("### Girdiler (Inputs)")
    col1, col2 = st.columns(2)

    with col1:
        flow_unit = st.selectbox("Flow Rate Unit", ["US gpm", "m3/h"])
        if flow_unit == "US gpm":
            q_gpm = st.number_input("Flow Rate (US gpm)", value=60.0, format="%.2f")
        else:
            q_m3h = st.number_input("Flow Rate (m3/h)", value=13.6, format="%.2f")
            q_gpm = m3_h_to_gpm(q_m3h)

        p1_unit = st.selectbox("P1 Unit", ["psia", "barg"])
        if p1_unit == "barg":
            p1_barg = st.number_input("Relieving Pressure P1 (barg)", value=2.64, format="%.2f")
            p1_psia = barg_to_psia(p1_barg)
        else:
            p1_psia = st.number_input("Relieving Pressure P1 (psia)", value=52.8, format="%.2f")

        valve_type = st.selectbox("Valve Type", ["conventional", "balanced_bellows", "pilot"])

    with col2:
        p2_unit = st.selectbox("P2 Unit", ["psia", "barg"])
        if p2_unit == "barg":
            p2_barg = st.number_input("Back Pressure P2 (barg)", value=0.07, format="%.2f")
            p2_psia = barg_to_psia(p2_barg)
        else:
            p2_psia = st.number_input("Back Pressure P2 (psia)", value=1.0, format="%.2f")

        g = st.number_input("Specific Gravity (G)", value=1.1, format="%.2f", help="Su=1.0; hafif hidrokarbonlar 0.5-0.8")
        mu_cp = st.number_input("Viscosity (cP)", value=1.0, format="%.2f", help=">100 cP icin Eq. 34 Kv duzeltmesi uygulanir")
        num_valves = st.number_input("Number of Parallel Valves", min_value=1, value=1, step=1)
        kc_check = st.checkbox("Rupture Disk Upstream (Kc = 0.9)")
        kc = 0.9 if kc_check else 1.0

    if st.button("HESAPLA", type="primary"):
        try:
            if valve_type == "pilot":
                res = calculate_pilot_liquid_area(
                    q_gpm=q_gpm, p1_psia=p1_psia, p2_psia=p2_psia,
                    g=g, mu_cp=mu_cp, kc=kc, num_valves=num_valves
                )
            else:
                res = calculate_liquid_relief_area(
                    q_gpm=q_gpm, p1_psia=p1_psia, p2_psia=p2_psia,
                    g=g, mu_cp=mu_cp, num_valves=num_valves,
                    valve_type=valve_type, kc=kc, kd=PRELIM_KD_LIQUID
                )
            letter = display_results(res)
            render_stl_download(letter, valve_type=valve_type)
            st.markdown("### Uygun Ticari Vanalar (Vendor DB)")
            valves = get_vendor_valves(letter, valve_type=valve_type, service="liquid")
            if valves:
                render_vendor_table(valves)
            else:
                st.info("Bu orifis için veritabanında ticari vana bulunamadı veya Paralel Vana sayısı yetersiz.")
        except Exception as e:
            st.error(f"Hesaplama hatası: {e}")

elif page == "2. Gas/Vapor Relief (Gaz Tahliye)":
    st.markdown("### Girdiler (Inputs)")
    col1, col2 = st.columns(2)

    with col1:
        flow_unit = st.selectbox("Flow Rate Unit", ["lb/h", "kg/h"], key="gas_flow")
        if flow_unit == "kg/h":
            w_kg_h = st.number_input("Mass Flow Rate (kg/h)", value=4369.0, format="%.1f")
            w_lb_h = kg_h_to_lb_h(w_kg_h)
        else:
            w_lb_h = st.number_input("Mass Flow Rate (lb/h)", value=9633.0, format="%.1f")

        p1_unit = st.selectbox("P1 Unit", ["psia", "barg"], key="gas_p1")
        if p1_unit == "barg":
            p1_barg = st.number_input("Relieving Pressure P1 (barg)", value=0.06, format="%.2f")
            p1_psia = barg_to_psia(p1_barg)
        else:
            p1_psia = st.number_input("Relieving Pressure P1 (psia)", value=15.4, format="%.2f")

    with col2:
        p2_unit = st.selectbox("P2 Unit", ["psia", "barg"], key="gas_p2")
        if p2_unit == "barg":
            p2_barg = st.number_input("Back Pressure P2 (barg)", value=0.01, format="%.2f")
            p2_psia = barg_to_psia(p2_barg)
        else:
            p2_psia = st.number_input("Back Pressure P2 (psia)", value=1.2, format="%.2f")

        t_unit = st.selectbox("Temperature Unit", ["Rankine", "°C"], key="gas_t")
        if t_unit == "°C":
            t_c = st.number_input("Relieving Temp (°C)", value=35.0, format="%.1f")
            t_rankine = c_to_rankine(t_c)
        else:
            t_rankine = st.number_input("Relieving Temp (Rankine)", value=554.0, format="%.1f")

        z = st.number_input("Compressibility (Z)", value=0.85, format="%.3f")
        mw = st.number_input("Molecular Weight (MW)", value=21.0, format="%.1f")
        k = st.number_input("Specific Heat Ratio (k)", value=1.3, format="%.2f")
        gas_valve_type = st.selectbox("Valve Type", ["conventional", "balanced_bellows", "pilot"], key="gas_vt")
        gas_kc_check = st.checkbox("Rupture Disk Upstream (Kc = 0.9)", key="gas_kc")
        gas_kc = 0.9 if gas_kc_check else 1.0
        num_valves = st.number_input("Number of Parallel Valves", min_value=1, value=1, step=1, key="gas_nv")

    if st.button("HESAPLA", type="primary"):
        try:
            if gas_valve_type == "pilot":
                res = calculate_pilot_gas_area(
                    w_lb_h=w_lb_h, p1_psia=p1_psia, p2_psia=p2_psia,
                    t_rankine=t_rankine, z=z, mw=mw, k=k,
                    kc=gas_kc, num_valves=num_valves,
                )
            else:
                if gas_valve_type == "balanced_bellows":
                    p1_gauge = max(p1_psia - ATMOSPHERIC_PSIA, 0.0)
                    set_psig_est = p1_gauge / 1.10
                    gas_kb = get_kb(p2_psia, set_psig_est, gas_valve_type, 10.0, ATMOSPHERIC_PSIA)
                else:
                    gas_kb = 1.0
                res = calculate_gas_relief_area(
                    w_lb_h, p1_psia, p2_psia, t_rankine, z, mw, k,
                    kd=PRELIM_KD_GAS, kb=gas_kb, kc=gas_kc, num_valves=num_valves,
                )
            letter = display_results(res, 'Required_Area_sqin')
            render_stl_download(letter, valve_type=gas_valve_type)
            st.info(f"Akış Rejimi: {res['Flow_Type']}")
            st.markdown("### Uygun Ticari Vanalar (Vendor DB)")
            valves = get_vendor_valves(letter, valve_type=gas_valve_type)
            if valves:
                render_vendor_table(valves)
            else:
                st.info("Bu orifis için veritabanında ticari vana bulunamadı veya Paralel Vana sayısı yetersiz.")
        except Exception as e:
            st.error(f"Hesaplama hatası: {e}")

elif page == "3. Two-Phase Flashing (İki Fazlı)":
    st.markdown("### Girdiler (Inputs)")
    col1, col2 = st.columns(2)

    with col1:
        flow_unit = st.selectbox("Flow Rate Unit", ["lb/h", "kg/h"], key="tp_flow")
        if flow_unit == "kg/h":
            w_kg_h = st.number_input("Mass Flow Rate (kg/h)", value=211500.0, format="%.1f")
            w_lb_h = kg_h_to_lb_h(w_kg_h)
        else:
            w_lb_h = st.number_input("Mass Flow Rate (lb/h)", value=466259.5, format="%.1f")

        p0_unit = st.selectbox("P0 Unit", ["psia", "bara"], key="tp_p0")
        if p0_unit == "bara":
            p0_bara = st.number_input("Relieving Pressure P0 (bara)", value=9.39, format="%.2f")
            p0_psia = bara_to_psia(p0_bara)
        else:
            p0_psia = st.number_input("Relieving Pressure P0 (psia)", value=136.14, format="%.2f")

    with col2:
        pback_unit = st.selectbox("Back Pressure Unit", ["psia", "barg"], key="tp_bp")
        if pback_unit == "barg":
            pback_barg = st.number_input("Back Pressure (barg)", value=0.0, format="%.2f")
            p_back = barg_to_psia(pback_barg)
        else:
            p_back = st.number_input("Back Pressure (psia)", value=14.0, format="%.2f")

        v0_unit = st.selectbox("v0 Unit", ["ft3/lb", "m3/kg"], key="tp_v0")
        if v0_unit == "m3/kg":
            v0_m3kg = st.number_input("Specific Vol at Inlet v0 (m3/kg)", value=0.000134, format="%.6f")
            v0 = m3_kg_to_ft3_lb(v0_m3kg)
        else:
            v0 = st.number_input("Specific Vol at Inlet v0 (ft3/lb)", value=0.00841, format="%.5f")

        v9_unit = st.selectbox("v9 Unit", ["ft3/lb", "m3/kg"], key="tp_v9")
        if v9_unit == "m3/kg":
            v9_m3kg = st.number_input("Specific Vol at 90% P0 v9 (m3/kg)", value=0.000144, format="%.6f")
            v9 = m3_kg_to_ft3_lb(v9_m3kg)
        else:
            v9 = st.number_input("Specific Vol at 90% P0 v9 (ft3/lb)", value=0.00901, format="%.5f")

        kd = st.number_input("Discharge Coeff (Kd)", value=0.85, format="%.2f")
        num_valves = st.number_input("Number of Parallel Valves", min_value=1, value=1, step=1, key="tp_nv")

    if st.button("HESAPLA", type="primary"):
        try:
            omega = calculate_omega_flashing(v0, v9)
            res = calculate_two_phase_area(w_lb_h, p0_psia, p_back, v0, omega, kd, num_valves=num_valves)
            letter = display_results(res, 'Required_Area_sqin')
            render_stl_download(letter)
            st.info(f"Omega (w): {res['Omega']:.3f} | Akış: {res['Flow_Type']}")
            st.markdown("### Uygun Ticari Vanalar (Vendor DB)")
            valves = get_vendor_valves(letter)
            if valves:
                render_vendor_table(valves)
            else:
                st.info("Bu orifis için veritabanında ticari vana bulunamadı veya Paralel Vana sayısı yetersiz.")
        except Exception as e:
            st.error(f"Hesaplama hatası: {e}")

elif page == "4. Fire Wetted (Yangın Islak Yüzey)":
    st.markdown("### Girdiler (Inputs)")
    col1, col2 = st.columns(2)

    with col1:
        area_unit = st.selectbox("Wetted Area Unit", ["sq.ft", "m2"])
        if area_unit == "m2":
            area_m2 = st.number_input("Wetted Area (m2)", value=1.19, format="%.3f")
            area = m2_to_sqft(area_m2)
        else:
            area = st.number_input("Wetted Area (sq.ft)", value=12.836, format="%.3f")

        hvap_unit = st.selectbox("Heat of Vap Unit", ["Btu/lb", "kcal/kg"])
        if hvap_unit == "kcal/kg":
            hvap_kcal = st.number_input("Latent Heat of Vap (kcal/kg)", value=27.8, format="%.1f")
            hvap = kcal_kg_to_btu_lb(hvap_kcal)
        else:
            hvap = st.number_input("Latent Heat of Vap (Btu/lb)", value=50.0, format="%.1f")

        f_factor = st.number_input("Environment Factor (F)", value=1.0, format="%.3f", min_value=0.03, max_value=1.0)

        adequate_drainage = st.checkbox(
            "Yeterli drenaj ve itfaiye mudahalesi (API 521 4.4.13.2.4.2)", value=False,
            help="Isaretlenmezse 34,500 katsayisi (drenaj/itfaiye kredisi yok), "
                 "isaretlenirse 21,000 katsayisi kullanilir.",
        )

    with col2:
        p1_unit = st.selectbox("P1 Unit", ["psia", "barg"], key="fw_p1")
        if p1_unit == "barg":
            p1_barg = st.number_input("Relieving Pressure P1 (barg)", value=0.64, format="%.2f")
            p1_psia = barg_to_psia(p1_barg)
        else:
            p1_psia = st.number_input("Relieving Pressure P1 (psia)", value=16.94, format="%.2f")

        p2_unit = st.selectbox("P2 Unit", ["psia", "barg"], key="fw_p2")
        if p2_unit == "barg":
            p2_barg = st.number_input("Back Pressure P2 (barg)", value=0.0, format="%.2f")
            p2_psia = barg_to_psia(p2_barg)
        else:
            p2_psia = st.number_input("Back Pressure P2 (psia)", value=14.7, format="%.2f")

        t_rankine = st.number_input("Gas Temp (°R)", value=564.67, format="%.2f")
        z = st.number_input("Compressibility (Z)", value=0.92, format="%.3f")
        mw = st.number_input("Molecular Weight (MW)", value=21.0, format="%.1f")
        k = st.number_input("Spec. Heat Ratio (k)", value=1.3, format="%.2f")

    if st.button("HESAPLA", type="primary"):
        try:
            w_lb_h, q_btu_h = calculate_fire_wetted_load(area, f_factor, hvap,
                                                         adequate_drainage=adequate_drainage)
            res = calculate_gas_relief_area(w_lb_h, p1_psia, p2_psia, t_rankine, z, mw, k)
            letter = display_results(res, 'Required_Area_sqin')
            render_stl_download(letter)
            st.metric("Heat Absorption (Btu/h)", f"{q_btu_h:.2f}")
            st.metric("Relief Load (lb/h)", f"{w_lb_h:.2f}")
            st.markdown("### Uygun Ticari Vanalar (Vendor DB)")
            valves = get_vendor_valves(letter)
            if valves:
                render_vendor_table(valves)
            else:
                st.info("Bu orifis için veritabanında ticari vana bulunamadı.")
        except Exception as e:
            st.error(f"Hesaplama hatası: {e}")

elif page == "5. Fire Unwetted (Yangın Kuru Yüzey)":
    st.markdown("### Girdiler (Inputs)")
    col1, col2 = st.columns(2)

    with col1:
        area_unit = st.selectbox("Exposed Area Unit", ["sq.ft", "m2"], key="fu_area")
        if area_unit == "m2":
            area_m2 = st.number_input("Exposed Area (m2)", value=4.1, format="%.3f")
            area = m2_to_sqft(area_m2)
        else:
            area = st.number_input("Exposed Area (sq.ft)", value=44.177, format="%.3f")

        p1_unit = st.selectbox("P1 Unit", ["psia", "barg"], key="fu_p1")
        if p1_unit == "barg":
            p1_barg = st.number_input("Relieving Pressure P1 (barg)", value=0.64, format="%.2f")
            p1_psia = barg_to_psia(p1_barg)
        else:
            p1_psia = st.number_input("Relieving Pressure P1 (psia)", value=16.94, format="%.2f")

    with col2:
        t_gas = st.number_input("Gas Temp (°R)", value=564.67, format="%.2f")
        t_wall = st.number_input("Wall Temp (°R)", value=1560.0, format="%.1f")
        k = st.number_input("Spec. Heat Ratio (k)", value=1.2, format="%.2f")

    if st.button("HESAPLA", type="primary"):
        try:
            a_req, f_prime = calculate_fire_unwetted_area(area, p1_psia, t_gas, t_wall, k)
            from core.valve_selection import select_orifice
            letter, sel_area = select_orifice(a_req)
            loading_pct = (
                (a_req / sel_area) * 100.0
                if (letter != "Multiple Valves Required" and isinstance(sel_area, (int, float)) and sel_area > 0)
                else None
            )
            res = {
                "Required_Area_sqin": a_req,
                "Selected_Orifice_Letter": letter,
                "Selected_Orifice_Area_sqin": sel_area,
                "Orifice_Loading_Pct": loading_pct,
                "F_Prime": f_prime,
            }
            st.info(f"F' Factor: {f_prime:.5f}")
            letter = display_results(res, "Required_Area_sqin")
            render_stl_download(letter)
            st.markdown("### Uygun Ticari Vanalar (Vendor DB)")
            valves = get_vendor_valves(letter)
            if valves:
                render_vendor_table(valves)
            else:
                st.info("Bu orifis icin veritabaninda ticari vana bulunamadi.")
        except Exception as e:
            st.error(f"Hesaplama hatasi: {e}")

elif page == "6. Thermal Expansion (Termal Genleşme)":
    st.markdown("### Girdiler (Inputs)")
    col1, col2 = st.columns(2)

    with col1:
        h_unit = st.selectbox("Heat Transfer Unit", ["BTU/h", "kW", "kcal/h"])
        if h_unit == "kW":
            h_kw = st.number_input("Heat Transfer (kW)", value=0.615, format="%.3f")
            h = kw_to_btu_h(h_kw)
        elif h_unit == "kcal/h":
            h_kcal = st.number_input("Heat Transfer (kcal/h)", value=529.2, format="%.1f")
            h = kcal_h_to_btu_h(h_kcal)
        else:
            h = st.number_input("Heat Transfer (BTU/h)", value=2100.0, format="%.1f")

        b = st.number_input("Expansion Coeff (B) [1/°F]", value=0.0005, format="%.6f")
        g = st.number_input("Specific Gravity (G)", value=0.85, format="%.2f")

    with col2:
        c = st.number_input("Specific Heat (C) [Btu/lb°F]", value=0.599, format="%.3f")
        mu_cp = st.number_input("Viscosity (cP)", value=51.0, format="%.1f")

        p1_unit = st.selectbox("P1 Unit", ["psia", "barg"], key="te_p1")
        if p1_unit == "barg":
            p1_barg = st.number_input("Relieving Pressure P1 (barg)", value=0.64, format="%.2f")
            p1_psia = barg_to_psia(p1_barg)
        else:
            p1_psia = st.number_input("Relieving Pressure P1 (psia)", value=16.94, format="%.2f")

        p2_unit = st.selectbox("P2 Unit", ["psia", "barg"], key="te_p2")
        if p2_unit == "barg":
            p2_barg = st.number_input("Back Pressure P2 (barg)", value=0.5, format="%.2f")
            p2_psia = barg_to_psia(p2_barg)
        else:
            p2_psia = st.number_input("Back Pressure P2 (psia)", value=1.0, format="%.2f")
        te_valve_type = st.selectbox("Valve Type", ["conventional", "balanced_bellows", "pilot"], key="te_vt")
        te_kc_check = st.checkbox("Rupture Disk Upstream (Kc = 0.9)", key="te_kc")
        te_kc = 0.9 if te_kc_check else 1.0

    if st.button("HESAPLA", type="primary"):
        try:
            q_gpm = calculate_thermal_expansion_load(b, h, g, c)
            st.metric("Relief Load (US GPM)", f"{q_gpm:.3f}")
            if te_valve_type == "pilot":
                res = calculate_pilot_liquid_area(q_gpm, p1_psia, p2_psia, g, mu_cp, kc=te_kc)
            else:
                res = calculate_liquid_relief_area(
                    q_gpm, p1_psia, p2_psia, g, mu_cp,
                    valve_type=te_valve_type, kc=te_kc, kd=PRELIM_KD_LIQUID,
                )
            letter = display_results(res)
            render_stl_download(letter, valve_type=te_valve_type)
            st.markdown("### Uygun Ticari Vanalar (Vendor DB)")
            valves = get_vendor_valves(letter, valve_type=te_valve_type, service="liquid")
            if valves:
                render_vendor_table(valves)
            else:
                st.info("Bu orifis için veritabanında ticari vana bulunamadı.")
        except Exception as e:
            st.error(f"Hesaplama hatası: {e}")

elif page == "7. Otomatik Dogrulama (Self-Test)":
    st.markdown("### API 520 / API 521 IQ/OQ Benchmark Suite")
    if st.button("Dogrulamayi Calistir (Run Self-Test)", type="primary"):
        report = run_benchmark_suite()
        if report["all_passed"]:
            st.success(f"DOGRULAMA BASARILI: {report['passed']}/{report['total']} benchmark gecti.")
        else:
            st.error(f"DOGRULAMA BASARISIZ: {report['passed']}/{report['total']} gecti.")
        st.dataframe(report["cases"], use_container_width=True)
    else:
        st.info("Tum API 520/521 analitik benchmark senaryolarini calistirmak icin butona basin.")

else:
    st.markdown("### Hakkında")
    st.write(f"PSV Sizing Suite - Gelismis Web Tabanli Muhendislik Platformu {__version_tag__}")
    st.write("Hesaplamalar API 520 Part I 10. baskı + Errata 1, API 520 Part II 7. baskı ve API 521 7. baskı esas alınarak yapılmaktadır.")
    st.write("6 modül: Liquid Relief, Gas/Vapor Relief, Two-Phase Flashing, Fire Wetted, Fire Unwetted, Thermal Expansion")
    st.info("Sonuçlar ön boyutlandırma içindir. Nihai vana seçimi için üretici sertifikalı kapasite verisi doğrulanmalıdır.")
