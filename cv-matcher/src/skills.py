"""Skill толь бичиг: canonical нэр -> alias-ууд, мөн normalize()."""

SKILLS = {
    "Python": ["python", "python3"],
    "JavaScript": ["javascript", "js"],
    "TypeScript": ["typescript", "ts"],
    "React": ["react", "reactjs", "react.js"],
    "Vue": ["vue", "vuejs", "vue.js"],
    "Angular": ["angular", "angularjs"],
    "Node.js": ["node.js", "nodejs", "node"],
    "Next.js": ["next.js", "nextjs"],
    "Django": ["django"],
    "FastAPI": ["fastapi"],
    "Flask": ["flask"],
    "Java": ["java"],
    "Spring Boot": ["spring boot", "springboot", "spring"],
    "Go": ["go", "golang"],
    "Rust": ["rust"],
    "C++": ["c++", "cpp"],
    "C#": ["c#", "csharp"],
    "PHP": ["php"],
    "Laravel": ["laravel"],
    "Kotlin": ["kotlin"],
    "Swift": ["swift"],
    "Flutter": ["flutter"],
    "SQL": ["sql"],
    "PostgreSQL": ["postgresql", "postgres"],
    "MySQL": ["mysql"],
    "MongoDB": ["mongodb", "mongo"],
    "Redis": ["redis"],
    "Elasticsearch": ["elasticsearch", "elastic"],
    "Kafka": ["kafka", "apache kafka"],
    "Docker": ["docker"],
    "Kubernetes": ["kubernetes", "k8s"],
    "Terraform": ["terraform"],
    "AWS": ["aws", "amazon web services"],
    "Google Cloud": ["google cloud", "gcp"],
    "Azure": ["azure"],
    "Linux": ["linux"],
    "Git": ["git"],
    "CI/CD": ["ci/cd", "cicd"],
    "REST API": ["rest api", "restful api", "rest"],
    "GraphQL": ["graphql"],
    "HTML": ["html", "html5"],
    "CSS": ["css", "css3"],
    "Tailwind CSS": ["tailwind css", "tailwind"],
    "Figma": ["figma"],
    "Machine Learning": ["machine learning", "ml", "машин сургалт"],
    "Deep Learning": ["deep learning"],
    "PyTorch": ["pytorch", "torch"],
    "TensorFlow": ["tensorflow"],
    "Pandas": ["pandas"],
    "NumPy": ["numpy"],
    "Excel": ["excel", "ms excel"],
    "Power BI": ["power bi", "powerbi"],
    "Tableau": ["tableau"],
    "Jira": ["jira"],
    "Scrum": ["scrum", "agile"],
}

# Model эдгээрийг сургалтын үеэр ХЭЗЭЭ Ч харахгүй. Test дээр "шинэ skill таньж чадах уу" гэдгийг шалгана.
HELDOUT_SKILLS = [
    "Rust", "Laravel", "Kafka", "Terraform", "Tableau", "Swift",
    "GraphQL", "Elasticsearch", "Flutter", "Angular", "Redis", "Power BI",
]
TRAIN_SKILLS = [s for s in SKILLS if s not in HELDOUT_SKILLS]

_ALIAS = {}
for canon, aliases in SKILLS.items():
    _ALIAS[canon.casefold()] = canon
    for a in aliases:
        _ALIAS[a.casefold()] = canon


def normalize(name):
    name = name.strip()
    return _ALIAS.get(name.casefold(), name)
