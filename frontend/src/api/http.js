import axios from "axios";

const api = axios.create({ baseURL: "/api" });

export const fetchHourlyTraffic  = (hours = 24)  => api.get("/traffic/hourly",        { params: { hours } });
export const fetchTimeline       = (minutes = 60) => api.get("/traffic/timeline",      { params: { minutes } });
export const fetchDemographics   = (hours = 24)   => api.get("/demographics/summary",  { params: { hours } });
export const fetchZones          = (hours = 24)   => api.get("/zones",                 { params: { hours } });
export const fetchDwell          = (hours = 24, limit = 500) => api.get("/analytics/dwell", { params: { hours, limit } });
export const fetchPeaks          = ()             => api.get("/analytics/peaks");

export default api;
