ALIASES = {
    "k8s": "Kubernetes",
    "js": "JavaScript",
    "ts": "TypeScript",
    "postgres": "PostgreSQL",
    "ml": "Machine Learning",
    "ai": "Artificial Intelligence",
    "nlp": "Natural Language Processing",
    "cv": "Computer Vision",
    "dl": "Deep Learning",
    "oop": "Object-Oriented Programming",
    "ci/cd": "CI/CD",
    "cicd": "CI/CD",
    "iac": "Infrastructure as Code",
    "db": "Database",
    "node": "Node.js",
    "nodejs": "Node.js",
    "reactjs": "React",
    "react.js": "React",
    "vuejs": "Vue.js",
    "vue.js": "Vue.js",
    "py": "Python",
    "golang": "Go",
    "dotnet": ".NET",
    "gql": "GraphQL",
    "lambda": "AWS Lambda",
    "ec2": "AWS EC2",
    "s3": "AWS S3",
    "rds": "AWS RDS",
}


def normalize(skill):
    key = " ".join(skill.strip().lower().split())
    return ALIASES.get(key, skill.strip())
