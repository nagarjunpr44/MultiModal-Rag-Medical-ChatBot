import axios from "axios";

export const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000/api";
// Source PDFs are served from the API's root (StaticFiles mount), not under /api
export const DOCS_BASE_URL = API_BASE_URL.replace(/\/api\/?$/, "");

export const apiClient = axios.create({ baseURL: API_BASE_URL });
