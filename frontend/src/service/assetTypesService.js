/**
 * service/assetTypesService.js
 * ----------------------------
 * The organisation's own asset types (Assets › Asset types): names beyond the common ones the Add Asset form offers, each
 * with its usual category and tag prefix. Kept apart from hrService so the existing hrService test mocks stay valid.
 */
import { api } from "./api";

export const getAssetTypes = () => api.get("/hr/assets/types");
export const createAssetType = (payload) => api.post("/hr/assets/types", payload);
export const deleteAssetType = (name) => api.delete("/hr/assets/types", { params: { name } });
