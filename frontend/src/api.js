import axios from 'axios';

const API_BASE = process.env.REACT_APP_API_URL || 'http://localhost:8000';
const API_KEY = process.env.REACT_APP_API_KEY;

const headers = { 'Content-Type': 'application/json' };
if (API_KEY) {
  headers['X-API-Key'] = API_KEY;
}

const api = axios.create({
  baseURL: API_BASE,
  headers,
});

export const calculateLiquidRelief = (data) =>
  api.post('/api/v1/liquid-relief', data).then((r) => r.data);

export const calculateGasRelief = (data) =>
  api.post('/api/v1/gas-relief', data).then((r) => r.data);

export const calculateTwoPhase = (data) =>
  api.post('/api/v1/two-phase', data).then((r) => r.data);

export const calculateFireWetted = (data) =>
  api.post('/api/v1/fire-wetted', data).then((r) => r.data);

export const calculateFireUnwetted = (data) =>
  api.post('/api/v1/fire-unwetted', data).then((r) => r.data);

export const calculateThermalExpansion = (data) =>
  api.post('/api/v1/thermal-expansion', data).then((r) => r.data);

export const calculateCompressiblePipe = (data) =>
  api.post('/api/v1/piping/compressible', data).then((r) => r.data);

export const calculateDirectIntegration = (data) =>
  api.post('/api/v1/direct-integration', data).then((r) => r.data);

export const calculateTwoPhaseFlash = (data) =>
  api.post('/api/v1/two-phase-flash', data).then((r) => r.data);

export const getOrifices = () =>
  api.get('/api/v1/orifices').then((r) => r.data);

export const getValves = (letter, params = {}) =>
  api.get(`/api/v1/valves/${encodeURIComponent(letter)}`, { params }).then((r) => r.data);

export const extractApiError = (err, fallback = 'Request failed') => {
  const detail = err?.response?.data?.detail;
  if (Array.isArray(detail)) {
    const msgs = detail.map((d) => {
      if (typeof d === 'string') return d;
      const loc = Array.isArray(d?.loc) ? d.loc.slice(1).join('.') : '';
      return loc ? `${loc}: ${d?.msg || JSON.stringify(d)}` : (d?.msg || JSON.stringify(d));
    });
    return msgs.join('; ') || fallback;
  }
  if (detail && typeof detail === 'object') {
    return detail.msg || JSON.stringify(detail);
  }
  return detail || err?.message || fallback;
};

export const getValvesSafe = async (letter, params = {}) => {
  if (!letter || String(letter).length > 2) {
    return { valves: [] };
  }
  try {
    return await getValves(letter, params);
  } catch (err) {
    if (err?.response?.status === 404) {
      return { valves: [] };
    }
    throw err;
  }
};

export const getSelfTest = () =>
  api.get('/api/v1/self-test').then((r) => r.data);

export const getProjects = () =>
  api.get('/api/v1/projects').then((r) => r.data);

export const getGeometry3DUrl = (letter, valveType = 'conventional', format = 'stl', cutaway = false) =>
  `${API_BASE}/api/v1/geometry/3d/${encodeURIComponent(letter)}?valve_type=${encodeURIComponent(valveType)}&format=${encodeURIComponent(format)}&cutaway=${Boolean(cutaway)}`;

export const downloadGeometry3D = async (letter, valveType = 'conventional', format = 'stl', cutaway = false) => {
  try {
    const safeLetter = encodeURIComponent(letter || 'G');
    const resp = await api.get(`/api/v1/geometry/3d/${safeLetter}`, {
      params: { valve_type: valveType, format, cutaway: Boolean(cutaway) },
      responseType: 'blob',
    });
    const blobUrl = window.URL.createObjectURL(new Blob([resp.data]));
    const link = document.createElement('a');
    link.href = blobUrl;
    link.setAttribute('download', `PSV_${letter}_${valveType}.${format}`);
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.URL.revokeObjectURL(blobUrl);
  } catch (err) {
    console.error('3D geometry download failed:', extractApiError(err, 'Download failed'));
  }
};

export const convertUnits = (data) =>
  api.post('/api/v1/convert', data).then((r) => r.data);

export const getEnvFactors = () =>
  api.get('/api/v1/env-factors').then((r) => r.data);

export const getHealth = () =>
  api.get('/health').then((r) => r.data);

export { API_BASE };
export default api;
