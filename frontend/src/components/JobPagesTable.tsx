import { JobStatusPip } from "@pdomain/pdomain-ui/primitives";
import type { OcrJobData } from "../api/useOcrJob";
import { APP_TEST_IDS } from "../lib/testids";

interface JobPagesTableProps {
  readonly pages: Readonly<OcrJobData["pages"]>;
  readonly onOpenPage: (pageIdx: number) => void;
}

export function JobPagesTable({ pages, onOpenPage }: JobPagesTableProps) {
  return (
    <table className="jobs-table" aria-label="Page results">
      <thead>
        <tr>
          <th scope="col" className="jobs-table__th">
            Page
          </th>
          <th scope="col" className="jobs-table__th">
            Status
          </th>
          <th scope="col" className="jobs-table__th">
            Preview
          </th>
        </tr>
      </thead>
      <tbody>
        {pages.map((page) => (
          <tr
            key={page.page_idx}
            className="jobs-table__row"
            style={{ cursor: "pointer" }}
            tabIndex={0}
            role="row"
            data-testid={APP_TEST_IDS.pageRow}
            onClick={() => onOpenPage(page.page_idx)}
            onKeyDown={(e) => {
              if (e.key === "Enter" || e.key === " ") {
                onOpenPage(page.page_idx);
              }
            }}
            aria-label={`Open page ${page.page_name}`}
          >
            <td className="results-page__page-name">{page.page_name}</td>
            <td className="results-page__page-status">
              <JobStatusPip state={page.state} />
            </td>
            <td className="results-page__page-preview">
              {page.text_preview ? page.text_preview.slice(0, 60) : "—"}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
