import axios from "axios";

const api = axios.create({ baseURL: "/api" });

export const fetchHourlyTraffic  = (params = {}) => api.get("/traffic/hourly",        { params });
export const fetchTimeline       = (params = {}) => api.get("/traffic/timeline",      { params });
export const fetchDemographics   = (params = {}) => api.get("/demographics/summary",  { params });
export const fetchDemographicSamples = (params = {}) => api.get("/demographics/samples", { params });
export const fetchZones          = (params = {}) => api.get("/zones",                 { params });
export const fetchDwell          = (params = {}) => api.get("/analytics/dwell",       { params });
export const fetchPeaks          = (params = {}) => api.get("/analytics/peaks",       { params });
export const fetchCalendar       = (params = {}) => api.get("/analytics/calendar",    { params });
export const fetchWeatherTraffic = (params = {}) => api.get("/analytics/weather-traffic", { params });
export const fetchComparison     = (params = {}) => api.get("/analytics/compare",       { params });
export const fetchDwellHistogram = (params = {}) => api.get("/analytics/dwell-histogram", { params });
export const fetchForecast       = (params = {}) => api.get("/analytics/forecast",      { params });
export const fetchTrafficSummary = (params = {}) => api.get("/traffic/summary",       { params });
export const eraseData           = (params = {}) => api.delete("/data",               { params });
export const fetchSnapshots      = (params = {}) => api.get("/snapshots",              { params });
export const clearSnapshots      = (params = {}) => api.delete("/snapshots",           { params });
export const deleteSnapshot      = (id)           => api.delete(`/snapshots/${id}`);

export const fetchCameras        = ()                        => api.get("/cameras");
export const createCamera        = (data)                    => api.post("/cameras", data);
export const updateCamera        = (id, data)                => api.put(`/cameras/${id}`, data);
export const deleteCamera        = (id)                      => api.delete(`/cameras/${id}`);
export const fetchCameraLines    = (id)                      => api.get(`/cameras/${id}/lines`);
export const saveCameraLines     = (id, lines)               => api.put(`/cameras/${id}/lines`, lines);

export const fetchSettings       = ()                        => api.get("/settings");
export const updateSettings      = (data)                    => api.put("/settings", data);

export const fetchWeatherCurrent = ()                        => api.get("/weather/current");
export const fetchWeatherHistory = (params = {})             => api.get("/weather/history", { params });
export const fetchHeatmap        = (params = {})             => api.get("/heatmap", { params });
export const fetchReportSummary  = (params = {})             => api.get("/reports/summary", { params });

export default api;
