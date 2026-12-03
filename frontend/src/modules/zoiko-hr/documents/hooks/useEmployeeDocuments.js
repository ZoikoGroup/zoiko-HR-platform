/** Admin → Employee Documents data (docs/new_docs/ZHR-DOCS-ARCH-001 §7.1). Read-only browsing, reminders, categories. */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { keys } from "../../../../service/queryKeys";
import {
  cancelScheduledReminder, createEmployeeCategory, deleteEmployeeCategory, getDocumentEmployee, getDocumentEmployeesSummary, getEmployeeCategoryFiles,
  listDocumentEmployees, listEmployeeCategories, removeEmployeeDocument, requestEmployeeDocument, revokeDocumentApproval, sendBulkReminders, sendEmployeeReminder,
  updateEmployeeCategory,
} from "../../../../service/documentsService";
import { invalidateAfterDecision } from "./invalidation";

// BUG-28: take back an approval / delete a file from an employee's container (refreshes the lists, queue and counts)
export function useRevokeApproval() {
  const qc = useQueryClient();
  return useMutation({ mutationFn: revokeDocumentApproval, onSettled: () => invalidateAfterDecision(qc) });
}
export function useRemoveDocument() {
  const qc = useQueryClient();
  return useMutation({ mutationFn: removeEmployeeDocument, onSettled: () => invalidateAfterDecision(qc) });
}

export function useRequestDocument() {
  const qc = useQueryClient();
  return useMutation({ mutationFn: requestEmployeeDocument, onSettled: () => qc.invalidateQueries({ queryKey: keys.documents.employees.all }) });
}
export function useDocumentEmployees(filters) {
  return useQuery({ queryKey: keys.documents.employees.list(filters), queryFn: ({ signal }) => listDocumentEmployees(filters, { signal }),
                    placeholderData: keepPreviousData });
}
export function useDocumentEmployeesSummary() {
  return useQuery({ queryKey: [...keys.documents.employees.all, "summary"], queryFn: getDocumentEmployeesSummary });
}
export function useDocumentEmployee(employeeId) {
  return useQuery({ queryKey: keys.documents.employees.detail(employeeId), queryFn: () => getDocumentEmployee(employeeId),
                    enabled: Boolean(employeeId) });
}
export function useEmployeeCategoryFiles(employeeId, categoryId) {
  return useQuery({ queryKey: keys.documents.employees.files(employeeId, categoryId),
                    queryFn: () => getEmployeeCategoryFiles(employeeId, categoryId), enabled: Boolean(employeeId && categoryId) });
}
export function useSendReminder() {
  const qc = useQueryClient();
  return useMutation({ mutationFn: sendEmployeeReminder, onSettled: () => qc.invalidateQueries({ queryKey: keys.documents.employees.all }) });
}
export function useSendBulkReminders() {
  const qc = useQueryClient();
  return useMutation({ mutationFn: sendBulkReminders, onSettled: () => qc.invalidateQueries({ queryKey: keys.documents.employees.all }) });
}
export function useCancelScheduledReminder() {
  const qc = useQueryClient();
  return useMutation({ mutationFn: cancelScheduledReminder, onSettled: () => qc.invalidateQueries({ queryKey: keys.documents.employees.all }) });
}
export function useEmployeeCategories() {
  return useQuery({ queryKey: keys.documents.employeeCategories(), queryFn: listEmployeeCategories });
}
function useCategoryChange(fn) {
  const qc = useQueryClient();
  return useMutation({ mutationFn: fn, onSettled: () => {
    qc.invalidateQueries({ queryKey: keys.documents.employeeCategories() });
    qc.invalidateQueries({ queryKey: keys.documents.employees.all });
    qc.invalidateQueries({ queryKey: keys.documents.me.all });
  } });
}
export const useCreateEmployeeCategory = () => useCategoryChange(createEmployeeCategory);
/**
 * A settings change shows at once (BUG-14): the row in the cached list is updated before the request goes out, put back
 * if the server refuses, and replaced by the server's copy when it answers. The list is re-read only once the last of
 * several quick changes has finished, so an older answer never flips a newer tick back.
 */
const CATEGORY_UPDATE = ["documents", "employee-category-update"];
export function useUpdateEmployeeCategory() {
  const qc = useQueryClient();
  const listKey = keys.documents.employeeCategories();
  const patchRow = (id, change) => qc.setQueryData(listKey, (old) => (old?.items
    ? { ...old, items: old.items.map((c) => (c.id === id ? { ...c, ...change } : c)) } : old));
  return useMutation({
    mutationKey: CATEGORY_UPDATE,
    mutationFn: ({ id, data }) => updateEmployeeCategory(id, data),
    onMutate: async ({ id, data }) => {
      await qc.cancelQueries({ queryKey: listKey });
      const row = qc.getQueryData(listKey)?.items?.find((c) => c.id === id);
      const before = row ? Object.fromEntries(Object.keys(data).map((k) => [k, row[k]])) : null;
      patchRow(id, data);
      return { before };
    },
    onError: (_e, { id }, ctx) => { if (ctx?.before) patchRow(id, ctx.before); },
    onSuccess: (saved, { id, data }) => {
      if (saved && typeof saved === "object") patchRow(id, Object.fromEntries(Object.keys(data).map((k) => [k, saved[k] ?? data[k]])));
    },
    onSettled: () => {
      if (qc.isMutating({ mutationKey: CATEGORY_UPDATE }) <= 1) qc.invalidateQueries({ queryKey: listKey });
      qc.invalidateQueries({ queryKey: keys.documents.employees.all });
      qc.invalidateQueries({ queryKey: keys.documents.me.all });
    },
  });
}
export const useDeleteEmployeeCategory = () => useCategoryChange(deleteEmployeeCategory);
