/*
 * The Organization Chart page. It opens from the Zoiko HR menu (/zoiko-hr/organization) and as a tab of the Employees
 * module (/zoiko-hr/employee-management/organization); only there are that module's tabs shown.
 */
import { useLocation } from "react-router-dom";
import HRPage from "../../../../components/HRPage";
import OrganizationChart from "../../../../modules/zoiko-hr/organization/OrganizationChart";
import SubNav from "./EmployeeManagementTabs";

export default function OrganizationPage() {
  const { pathname } = useLocation();
  return (
    <HRPage title="Organization Chart" subtitle="Departments, teams, positions and who reports to whom.">
      {pathname.startsWith("/zoiko-hr/employee-management") && <SubNav />}
      <OrganizationChart />
    </HRPage>
  );
}
