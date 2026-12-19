import ProjectAdmin from "./ProjectAdmin";
export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  return <ProjectAdmin id={Number((await params).id)} />;
}
